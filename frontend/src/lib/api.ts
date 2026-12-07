import { ManagerSearchResult, ManagerSquad } from "@/types/fpl";

const API_URL =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") || "http://localhost:8000";

export async function searchManagers(
  query: string
): Promise<ManagerSearchResult[]> {
  const res = await fetch(
    `${API_URL}/api/squad/search?q=${encodeURIComponent(query)}`,
    { cache: "no-store" }
  );
  if (!res.ok) throw new Error("Could not search teams right now.");
  const data = await res.json();
  return data.results || [];
}

export async function fetchSquad(
  managerId: number,
  event?: number | null
): Promise<ManagerSquad> {
  const qs = event ? `?event=${event}` : "";
  const res = await fetch(`${API_URL}/api/squad/${managerId}${qs}`, {
    cache: "no-store",
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.detail || "Could not load that FPL team.");
  }
  return res.json();
}

export async function submitFeedback(
  traceId: string,
  score: 1 | 0,
  comment?: string
): Promise<void> {
  const res = await fetch(`${API_URL}/api/feedback`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ trace_id: traceId, score, comment }),
  });
  if (!res.ok) throw new Error("Failed to submit feedback");
}

export interface StreamHandlers {
  onMeta?: (data: { thread_id: string; trace_id: string }) => void;
  onStep?: (data: { node: string; status: string }) => void;
  onFinal?: (data: {
    thread_id: string;
    trace_id: string;
    answer: string;
  }) => void;
  onError?: (detail: string) => void;
}

export async function streamChat(
  params: { message: string; threadId?: string; managerId?: number | null },
  handlers: StreamHandlers
): Promise<void> {
  const res = await fetch(`${API_URL}/api/chat/stream`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      message: params.message,
      thread_id: params.threadId || null,
      manager_id: params.managerId || null,
    }),
  });

  if (!res.ok || !res.body) {
    throw new Error("Could not reach the scout right now. Please try again.");
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    const chunks = buffer.split("\n\n");
    buffer = chunks.pop() || "";

    for (const chunk of chunks) {
      let eventType = "message";
      const dataLines: string[] = [];
      for (const line of chunk.split("\n")) {
        if (line.startsWith("event:")) {
          eventType = line.slice(6).trim();
        } else if (line.startsWith("data:")) {
          dataLines.push(line.slice(5).trim());
        }
      }
      if (!dataLines.length) continue;
      const payload = JSON.parse(dataLines.join("\n"));

      if (eventType === "meta") handlers.onMeta?.(payload);
      else if (eventType === "step") handlers.onStep?.(payload);
      else if (eventType === "final") handlers.onFinal?.(payload);
      else if (eventType === "error")
        handlers.onError?.(payload.detail || "Something went wrong.");
    }
  }
}
