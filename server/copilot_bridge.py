"""Use the garam-chai agents from inside Jantt's AI Copilot.

Jantt's Copilot can talk to any OpenAI-compatible endpoint. This server is
one: in Jantt choose the "OpenAI-compatible" provider, set the base URL to
http://localhost:<BRIDGE_PORT>/v1, any API key, and the model "garam-chai".

Each message is routed:
- new_idea      -> extractor + matcher + planner (or revise, if it continues a saved idea)
- revise_idea   -> revise the open idea's plan
- edit_schedule -> passed straight to the LLM with Jantt's own prompt
                   (date moves, status changes, questions), as the Copilot normally works

Agent replies follow the Copilot's contract: 1-2 sentences, then one ```json
block. Tasks the revision dropped are sent with "_deleted": true. Jantt shows a
diff preview before applying anything.

Run from the project folder:  python3 -m server.copilot_bridge
"""
import asyncio
import json
import re
import time
import uuid

import uvicorn
from langchain_core.prompts import ChatPromptTemplate
from starlette.applications import Starlette
from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Route

from agents.contextualizer import contextualize
from agents.extractor import extract_idea
from agents.matcher import embed, judge_continuation
from agents.names import PROSPECT, RUNNING
from agents.planner import plan_idea, revise_plan
from agents.schemas import CopilotIntent, IdeaPlan
from config import BRIDGE_PORT, JUDGE_MODEL, PLANNER_MODEL, SIMILARITY_THRESHOLD, get_llm
from integrations.jantt_files import (
    idea_id_of,
    plan_path,
    plan_to_jantt,
    read_doc,
    removed_task_ids,
    write_doc,
)
from memory.db import find_similar_ideas, free_names, get_idea, init_db, save_idea, update_idea

MODEL_ID = "garam-chai"
PLAN_BLOCK = re.compile(r"### CURRENT PLAN AST\s*```json\s*(.*?)```", re.S)

# Only the Jantt web app and local pages may call this server from a browser.
ALLOWED_ORIGIN = re.compile(r"^(https://ahmadhassan-bted\.github\.io|https?://(localhost|127\.0\.0\.1)(:\d+)?)$")


# ---------- routing ----------

router_prompt = ChatPromptTemplate.from_messages([
    (
        "system",
        "Classify the user's message to a project-planning assistant. {plan_state}",
    ),
    ("human", "{message}"),
])


def classify(message: str, current: dict | None) -> str:
    if current and current.get("tasks"):
        state = f'A plan titled "{current.get("meta", {}).get("title", "untitled")}" is open.'
    else:
        state = "No plan is open yet."
    llm = get_llm(JUDGE_MODEL, temperature=0)
    chain = router_prompt | llm.with_structured_output(CopilotIntent)
    return chain.invoke({"plan_state": state, "message": message}).intent


def current_plan(messages: list[dict]) -> dict | None:
    for m in messages:
        if m.get("role") == "system":
            match = PLAN_BLOCK.search(m.get("content", ""))
            if match:
                try:
                    return json.loads(match.group(1))
                except json.JSONDecodeError:
                    return None
    return None


def last_user_message(messages: list[dict]) -> str:
    for m in reversed(messages):
        if m.get("role") == "user":
            return m.get("content", "")
    return ""


# ---------- agent handlers (sync; run in a thread) ----------

def _reply(summary: str, doc: dict, deleted: list[str]) -> str:
    out = dict(doc)
    out["tasks"] = doc["tasks"] + [{"id": d, "_deleted": True} for d in deleted]
    return f"{summary}\n\n```json\n{json.dumps(out, indent=2)}\n```"


def handle_revise(idea_id: int, text: str, current: dict | None, lead: str = "") -> str:
    row = get_idea(idea_id)
    if row is None:
        return "I couldn't find this idea in garam-chai's memory."
    if row["stage"] not in RUNNING:
        return f"{row['code']} is {row['stage']}, so its plan can't be revised here."
    plan = revise_plan(row["title"], row["raw_text"], IdeaPlan.model_validate_json(row["plan"]), text)
    update_idea(idea_id, text, plan)
    path = plan_path(row["code"])
    previous = current if idea_id_of(current) == idea_id else read_doc(path)
    doc = plan_to_jantt(idea_id, row["title"], plan, previous, code=row["code"])
    write_doc(path, doc)
    deleted = removed_task_ids(current, doc)
    summary = (
        f"{lead}Revised {row['code']} “{row['title']}”: "
        f"{sum(1 for t in doc['tasks'] if not t.get('milestone'))} tasks, now ending {doc['meta']['end']}."
    )
    return _reply(summary, doc, deleted)


def handle_new_idea(text: str, current: dict | None) -> str:
    card = extract_idea(text)
    embedding = embed(card.scope)
    candidates = find_similar_ideas(embedding, SIMILARITY_THRESHOLD)
    if candidates:
        verdict = judge_continuation(text, card.scope, candidates)
        if verdict.is_continuation:
            return handle_revise(verdict.idea_id, text, current, lead=f"This continues a saved idea ({verdict.reason}) ")

    free_ores, free_countries = free_names()
    if not free_ores and not free_countries:
        return ("All 8 ores and all 4 prospect countries are taken, so this idea wasn't saved. "
                "Finish, park or remove an idea in the garam-chai CLI first.")
    plan = plan_idea(text, card) if free_ores else None
    row = save_idea(text, card, plan, embedding)
    if row is None:
        return "Every name was taken just now, so this idea wasn't saved."
    if row["stage"] == PROSPECT:
        return (f"All 8 ores are taken, so “{card.title}” waits as prospect {row['code']}, unplanned. "
                f"Assay it in the garam-chai CLI ('assay {row['name']}') once an ore is free.")
    doc = plan_to_jantt(row["id"], card.title, plan, code=row["code"])
    write_doc(plan_path(row["code"]), doc)
    deleted = removed_task_ids(current, doc)
    summary = (
        f"Planned new idea {row['code']} “{card.title}” ({', '.join(card.tags)}): "
        f"{sum(1 for t in doc['tasks'] if not t.get('milestone'))} tasks, "
        f"{doc['meta']['start']} → {doc['meta']['end']}."
    )
    if deleted:
        summary += f" It replaces the {len(deleted)} tasks in the open plan; reject the preview to keep them."
    return _reply(summary, doc, deleted)


def resolve_follow_up(messages: list[dict], current: dict | None) -> str:
    """Conversation memory: the Copilot sends the whole chat with every request,
    so resolve the latest message against it (and the open idea)."""
    chat = [(m["role"], m.get("content", "")) for m in messages if m.get("role") in {"user", "assistant"}]
    if len(chat) < 2:
        return last_user_message(messages)
    *history, (_, latest) = chat
    # Strip the plan JSON from earlier replies: long, and not needed to resolve references.
    history = [(r, re.sub(r"```json.*?```", "[plan]", c, flags=re.S)) for r, c in history[-10:]]
    idea_id = idea_id_of(current)
    row = get_idea(idea_id) if idea_id is not None else None
    focus = f"{row['name']} ({row['title']}): {row['scope'] or ''}" if row else None
    return contextualize(latest, history, focus).standalone.strip() or latest


def run_agents(messages: list[dict]) -> str | None:
    """Return the agents' reply, or None to pass the request to the plain LLM."""
    current = current_plan(messages)
    text = resolve_follow_up(messages, current)
    intent = classify(text, current)
    if intent == "new_idea":
        return handle_new_idea(text, current)
    if intent == "revise_idea" and idea_id_of(current) is not None:
        return handle_revise(idea_id_of(current), text, current)
    return None


# ---------- OpenAI-compatible HTTP ----------

def _chunk(cid: str, content: str | None = None, finish: str | None = None) -> str:
    delta = {"content": content} if content is not None else {}
    payload = {
        "id": cid, "object": "chat.completion.chunk", "created": int(time.time()), "model": MODEL_ID,
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
    }
    return f"data: {json.dumps(payload)}\n\n"


async def stream_reply(messages: list[dict]):
    cid = f"chatcmpl-{uuid.uuid4().hex}"
    job = asyncio.create_task(asyncio.to_thread(run_agents, messages))
    try:
        while not job.done():
            yield ": working\n\n"  # SSE comment: keeps the connection open, ignored by the Copilot
            await asyncio.wait({job}, timeout=5)
        reply = job.result()
        if reply is not None:
            yield _chunk(cid, reply)
        else:
            llm = get_llm(PLANNER_MODEL, temperature=0.2)
            async for piece in llm.astream(messages):
                if piece.content:
                    yield _chunk(cid, piece.content)
    except Exception as exc:  # show the error in the Copilot instead of a silent hang
        yield _chunk(cid, f"garam-chai bridge error: {type(exc).__name__}: {exc}")
    yield _chunk(cid, finish="stop")
    yield "data: [DONE]\n\n"


async def chat_completions(request):
    body = await request.json()
    messages = body.get("messages", [])
    if body.get("stream"):
        return StreamingResponse(stream_reply(messages), media_type="text/event-stream")

    reply = await asyncio.to_thread(run_agents, messages)
    if reply is None:
        reply = (await get_llm(PLANNER_MODEL, temperature=0.2).ainvoke(messages)).content
    return JSONResponse({
        "id": f"chatcmpl-{uuid.uuid4().hex}", "object": "chat.completion", "created": int(time.time()),
        "model": MODEL_ID,
        "choices": [{"index": 0, "message": {"role": "assistant", "content": reply}, "finish_reason": "stop"}],
    })


async def models(_request):
    return JSONResponse({"object": "list", "data": [{"id": MODEL_ID, "object": "model", "owned_by": "garam-chai"}]})


class CORS:
    """CORS + Private Network Access, so the hosted Jantt page may call localhost."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = dict(scope["headers"])
        origin = headers.get(b"origin", b"").decode()
        extra = [(b"access-control-allow-origin", origin.encode()), (b"vary", b"Origin")] if ALLOWED_ORIGIN.match(origin) else []

        if scope["method"] == "OPTIONS":
            await send({"type": "http.response.start", "status": 204, "headers": extra + [
                (b"access-control-allow-methods", b"GET, POST, OPTIONS"),
                (b"access-control-allow-headers", headers.get(b"access-control-request-headers", b"authorization, content-type")),
                (b"access-control-allow-private-network", b"true"),
                (b"access-control-max-age", b"600"),
            ]})
            await send({"type": "http.response.body", "body": b""})
            return

        async def send_with_cors(message):
            if message["type"] == "http.response.start":
                message["headers"] = list(message.get("headers", [])) + extra
            await send(message)

        await self.app(scope, receive, send_with_cors)


app = CORS(Starlette(routes=[
    Route("/v1/chat/completions", chat_completions, methods=["POST"]),
    Route("/chat/completions", chat_completions, methods=["POST"]),
    Route("/v1/models", models),
    Route("/models", models),
]))


if __name__ == "__main__":
    init_db()
    print(f"garam-chai Copilot bridge on http://127.0.0.1:{BRIDGE_PORT}/v1  (model: {MODEL_ID})")
    uvicorn.run(app, host="127.0.0.1", port=BRIDGE_PORT, log_level="warning")
