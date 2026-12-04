from datetime import datetime, timezone


def utcnow():
    return datetime.now(timezone.utc)


def aware(value):
    return (
        value.replace(tzinfo=timezone.utc)
        if value.tzinfo is None
        else value.astimezone(timezone.utc)
    )


def rfc3339(value):
    return aware(value).isoformat().replace("+00:00", "Z") if value else None
