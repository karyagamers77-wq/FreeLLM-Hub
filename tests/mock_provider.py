"""Tool-using fake model: asks the agent to create hub-ok.txt, then says it is done."""
import json
import re
import time

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

app = FastAPI()
SEEN = []
COMMAND = "echo hub-ok > hub-ok.txt"


def decide(body):
    """Return (text, tool_call or None)."""
    if any(m.get("role") == "tool" for m in body["messages"]):
        done = json.dumps(body["messages"])
        if "COMPLETE_TASK_AND_SUBMIT" not in done:  # mini-swe-agent's way of finishing
            for t in body.get("tools", []):
                if t["function"]["name"] == "bash" and "Submit" in json.dumps(body["messages"][:2]) + done:
                    return "", ("bash", {"command": "echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT"})
        if any(t["function"]["name"] == "submit_and_exit" for t in body.get("tools", [])):  # Cline
            schema = next(t["function"] for t in body["tools"] if t["function"]["name"] == "submit_and_exit")
            args = {k: True if v.get("type") == "boolean" else "Done."
                    for k, v in schema.get("parameters", {}).get("properties", {}).items()}
            return "", ("submit_and_exit", args)
        return "Done.", None
    for t in body.get("tools", []):
        name, params = t["function"]["name"], t["function"].get("parameters", {})
        if not re.search(r"(^|_)(bash|shell|terminal|run_commands)$", name):
            continue
        props = params.get("properties", {})
        args = {k: "x" for k in params.get("required", []) if props.get(k, {}).get("type") == "string"}
        if "commands" in props:
            args["commands"] = [COMMAND]
        else:
            args["command"] = COMMAND
        return "", (name, args)
    # aider has no tools: it edits files through a text block
    return "hub-ok.txt\n```\nhub-ok\n```\n", None


@app.get("/saw-roblox")
def saw_roblox():
    """Did any request since the last call offer the Roblox MCP tool to the model?"""
    found = any("list_roblox_studios" in json.dumps(b.get("tools", [])) for b in SEEN)
    SEEN.clear()
    return {"saw": found}


@app.post("/v1/chat/completions")
async def chat(request: Request):
    body = await request.json()
    SEEN.append(body)
    text, call = decide(body)
    message = {"role": "assistant", "content": text or None}
    if call:
        message["tool_calls"] = [{"index": 0, "id": f"call_{len(SEEN)}", "type": "function",
                                  "function": {"name": call[0], "arguments": json.dumps(call[1])}}]
    finish = "tool_calls" if call else "stop"
    base = {"id": "mock", "created": int(time.time()), "model": body["model"]}
    usage = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
    if not body.get("stream"):
        return JSONResponse({**base, "object": "chat.completion", "usage": usage,
                             "choices": [{"index": 0, "message": message, "finish_reason": finish}]})

    def events():
        for choices, extra in (([{"index": 0, "delta": message, "finish_reason": None}], {}),
                               ([{"index": 0, "delta": {}, "finish_reason": finish}], {}),
                               ([], {"usage": usage})):
            yield f"data: {json.dumps({**base, 'object': 'chat.completion.chunk', 'choices': choices, **extra})}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(events(), media_type="text/event-stream")
