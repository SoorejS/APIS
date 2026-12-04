"use client";
import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { createNamespace, createPrompt, activateInitialPrompt } from "@/lib/api-client";
import { Card, CardHeader, CardTitle, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";

export function PromptSetup() {
  const cache=useQueryClient();
  const [name,setName]=useState("");const [provider,setProvider]=useState("openai");
  const [content,setContent]=useState("");const [constraints,setConstraints]=useState("");
  // Keep intermediate identifiers so a failed step can be retried without creating duplicates.
  const [namespaceId,setNamespaceId]=useState("");const [promptId,setPromptId]=useState("");
  const setup=useMutation({mutationFn:async()=>{
    let ns=namespaceId;
    if(!ns){ns=(await createNamespace({name,constraints:{must_preserve:constraints.split("\n").map(s=>s.trim()).filter(Boolean)},iteration_policy:{provider,autonomous_enabled:false}})).id;setNamespaceId(ns);}
    let prompt=promptId;
    if(!prompt){prompt=(await createPrompt(ns,"v1",content)).id;setPromptId(prompt);}
    return activateInitialPrompt(prompt);
  },onSuccess:()=>{cache.invalidateQueries();}});
  const field="w-full rounded border bg-background p-2 text-sm";
  return <Card><CardHeader><CardTitle>Set up an application</CardTitle></CardHeader><CardContent className="space-y-3">
    <p className="text-sm text-muted-foreground">Create an initial prompt and its required constraints. Later replacements must pass evaluation and observed rollout. Configure the selected provider on the server before sending requests.</p>
    <label className="block">Application name<input aria-label="Application name" className={field} value={name} pattern="[a-zA-Z0-9_-]+" maxLength={255} disabled={!!namespaceId} onChange={e=>setName(e.target.value)} /></label>
    <label className="block">Provider<select aria-label="Application provider" className={field} value={provider} disabled={!!namespaceId} onChange={e=>setProvider(e.target.value)}>{["openai","gemini","claude","ollama"].map(p=><option key={p}>{p}</option>)}</select></label>
    <label className="block">Initial instructions<textarea aria-label="Initial instructions" rows={4} className={field} value={content} maxLength={12000} disabled={!!promptId} onChange={e=>setContent(e.target.value)} /></label>
    <label className="block">Required constraints, one per line<textarea aria-label="Required constraints" rows={3} className={field} value={constraints} disabled={!!namespaceId} onChange={e=>setConstraints(e.target.value)} /></label>
    <Button disabled={!/^[a-zA-Z0-9_-]+$/.test(name)||!content.trim()||setup.isPending||setup.isSuccess} onClick={()=>setup.mutate()}>{setup.isPending?"Setting up…":namespaceId?"Finish setup":"Create and activate initial prompt"}</Button>
    {setup.error&&<p role="alert" className="text-red-500">{setup.error.message}</p>}
    {setup.isSuccess&&<p role="status">Application ready. Use its name when generating responses.</p>}
  </CardContent></Card>;
}
