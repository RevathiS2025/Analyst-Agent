"""The AI loop shared by the incident investigation and the weekly digest: one tool call per step."""
import json

from src.ai.client import AiError, chat


def run_loop(client, model, messages, tools, final_tool, handle, max_steps):
    """Run until the AI hands in a valid final answer or the steps run out.

    handle(tool_name, args) -> (text for the AI, answer or None). An answer ends the loop.
    The last step forces the AI to call final_tool. Returns (answer or None, steps used, reason if None).
    """
    for step in range(1, max_steps + 1):
        last = step == max_steps
        print(f"AI step {step} of {max_steps}{' (must submit now)' if last else ''}")
        choice = {"type": "function", "function": {"name": final_tool}} if last else "auto"
        try:
            reply = chat(client, model=model, messages=messages, tools=tools, tool_choice=choice,
                         parallel_tool_calls=False, max_tokens=1500).choices[0].message
        except AiError as e:
            return None, step - 1, str(e)

        if not reply.tool_calls:
            messages.append({"role": "assistant", "content": reply.content or ""})
            messages.append({"role": "user", "content": f"Call a tool: run_sql or {final_tool}."})
            continue

        call = reply.tool_calls[0]  # one at a time; any others are ignored
        messages.append({"role": "assistant", "content": reply.content or "", "tool_calls": [{
            "id": call.id, "type": "function",
            "function": {"name": call.function.name, "arguments": call.function.arguments}}]})
        try:
            args = json.loads(call.function.arguments or "{}")
        except json.JSONDecodeError:
            args = None

        answer = None
        if args is None:
            text = json.dumps({"error": "The arguments were not valid JSON."})
        else:
            text, answer = handle(call.function.name, args)
        if answer is not None:
            print(f"AI submitted its answer after {step} step(s).")
            return answer, step, None
        messages.append({"role": "tool", "tool_call_id": call.id, "content": text})

    return None, max_steps, f"No valid answer within {max_steps} steps."
