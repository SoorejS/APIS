from sqlalchemy import create_engine, event, select, inspect
from sqlalchemy.orm import Session, declarative_base, sessionmaker, with_loader_criteria
from backend.core.config import settings

Base = declarative_base()


def _make_engine(url: str):
    connect_args = {}
    if url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
    result = create_engine(url, pool_pre_ping=True, connect_args=connect_args)
    if url.startswith("sqlite"):

        @event.listens_for(result, "connect")
        def enforce_foreign_keys(connection, record):
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA busy_timeout=5000")

    return result


engine = _make_engine(settings.SQLALCHEMY_DATABASE_URI)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def get_db():
    from backend.core.security import current_principal

    db = SessionLocal()
    db.info["principal"] = current_principal.get()
    try:
        yield db
    finally:
        db.close()


@event.listens_for(Session, "do_orm_execute")
def scope_namespace_reads(state):
    principal = state.session.info.get("principal")
    if not principal or principal.namespace_ids is None:
        return
    from backend.models import models

    allowed = principal.namespace_ids
    options = [
        with_loader_criteria(
            models.PromptNamespace, models.PromptNamespace.id.in_(allowed), include_aliases=True
        )
    ]
    for mapper in Base.registry.mappers:
        cls = mapper.class_
        if hasattr(cls, "namespace_id"):
            options.append(
                with_loader_criteria(cls, cls.namespace_id.in_(allowed), include_aliases=True)
            )
    interaction_ids = select(models.Interaction.id).where(
        models.Interaction.namespace_id.in_(allowed)
    )
    experiment_ids = select(models.OptimizationExperiment.id).where(
        models.OptimizationExperiment.namespace_id.in_(allowed)
    )
    options.extend(
        [
            with_loader_criteria(
                models.FeedbackSignal,
                models.FeedbackSignal.interaction_id.in_(interaction_ids),
                include_aliases=True,
            ),
            with_loader_criteria(
                models.CandidateConfiguration,
                models.CandidateConfiguration.experiment_id.in_(experiment_ids),
                include_aliases=True,
            ),
        ]
    )
    state.statement = state.statement.options(*options)


@event.listens_for(Session, "before_flush")
def scope_namespace_writes(session, context, instances):
    lease = session.info.get("task_lease")
    if lease:
        from backend.models.models import DurableTask
        from backend.core.time import utcnow, aware

        row = (
            session.connection()
            .execute(
                select(DurableTask.lease_owner, DurableTask.lease_until, DurableTask.status).where(
                    DurableTask.id == lease[0]
                )
            )
            .first()
        )
        if (
            not row
            or row.lease_owner != lease[1]
            or row.status != "running"
            or not row.lease_until
            or aware(row.lease_until) <= utcnow()
        ):
            raise RuntimeError("Worker lease lost; transaction rejected")
    from backend.models.models import EvaluationDataset, LivingBenchmarkCase

    for item in session.dirty:
        if isinstance(item, EvaluationDataset) and session.is_modified(item):
            raise ValueError("Registered evaluation datasets are immutable")
        if isinstance(item, LivingBenchmarkCase):
            state = inspect(item)
            previously_valid = state.attrs.is_validated.history.deleted
            if (
                True in previously_valid
                or (item.is_validated and not state.attrs.is_validated.history.has_changes())
            ) and any(
                state.attrs[key].history.has_changes()
                for key in [
                    "input_prompt",
                    "expected_output_criteria",
                    "assertion_type",
                    "is_validated",
                    "suite_id",
                    "namespace_id",
                ]
            ):
                raise ValueError("Reviewed benchmark cases are immutable")
    principal = session.info.get("principal")
    if not principal or principal.namespace_ids is None:
        return
    from fastapi import HTTPException
    from backend.models.models import PromptNamespace

    for item in session.new | session.dirty | session.deleted:
        if isinstance(item, PromptNamespace) and item in session.new:
            raise HTTPException(403, "Scoped credentials cannot create namespaces")
        namespace_id = (
            item.id if isinstance(item, PromptNamespace) else getattr(item, "namespace_id", None)
        )
        if namespace_id is not None and namespace_id not in principal.namespace_ids:
            raise HTTPException(403, "Namespace access denied")
