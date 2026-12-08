"use client";

import React, { useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  Loader2,
  RotateCcw,
  Send,
  Sparkles,
  ThumbsDown,
  ThumbsUp,
} from "lucide-react";
import { streamChat, submitFeedback } from "@/lib/api";
import { ChatMessage } from "@/types/fpl";

interface ChatPanelProps {
  managerId: number | null;
  teamName: string | null;
  externalPrompt: string | null;
  onConsumeExternalPrompt: () => void;
}

const GENERAL_PROMPTS = [
  "Who are the best budget midfielders under £7.5m right now?",
  "Which defenders under £5.5m have the easiest next 3 fixtures?",
  "Compare Saka and Palmer over their last 5 Gameweeks",
  "Which popular players have injury doubts right now?",
];

const SQUAD_PROMPTS = [
  "Who should I captain from my team this Gameweek?",
  "Which player in my squad should I transfer out, and who should replace them?",
  "How do my defenders' next 3 fixtures look?",
  "Are any players in my squad injured or doubtful?",
];

function friendlyStepLabel(node: string, hasSquad: boolean): string {
  switch (node) {
    case "squad_loader":
      return hasSquad ? "Reviewing your squad..." : "Planning your analysis...";
    case "planner":
      return "Planning your analysis...";
    case "entity_resolver":
      return "Looking up players & teams...";
    case "cypher_generator":
    case "cypher_executor":
      return "Crunching stats & upcoming fixtures...";
    case "synthesizer":
    case "output_guard":
      return "Writing your recommendation...";
    default:
      return "Scouting...";
  }
}

export function ChatPanel({
  managerId,
  teamName,
  externalPrompt,
  onConsumeExternalPrompt,
}: ChatPanelProps) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [threadId, setThreadId] = useState<string | undefined>(undefined);
  const [sending, setSending] = useState(false);
  const bottomRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (externalPrompt) {
      setInput(externalPrompt);
      onConsumeExternalPrompt();
    }
  }, [externalPrompt, onConsumeExternalPrompt]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  const sendMessage = async (text: string) => {
    const trimmed = text.trim();
    if (!trimmed || sending) return;

    const userMsg: ChatMessage = {
      id: `u-${Date.now()}`,
      role: "user",
      content: trimmed,
    };
    const assistantId = `a-${Date.now() + 1}`;
    const placeholder: ChatMessage = {
      id: assistantId,
      role: "assistant",
      content: "",
      currentStepLabel: "Scouting...",
      isStreaming: true,
    };

    setMessages((prev) => [...prev, userMsg, placeholder]);
    setInput("");
    setSending(true);

    try {
      await streamChat(
        { message: trimmed, threadId, managerId },
        {
          onMeta: (meta) => {
            setThreadId(meta.thread_id);
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId ? { ...m, traceId: meta.trace_id } : m
              )
            );
          },
          onStep: (step) => {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId
                  ? {
                      ...m,
                      currentStepLabel: friendlyStepLabel(
                        step.node,
                        Boolean(managerId)
                      ),
                    }
                  : m
              )
            );
          },
          onFinal: (finalData) => {
            setThreadId(finalData.thread_id);
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId
                  ? {
                      ...m,
                      content: finalData.answer,
                      traceId: finalData.trace_id,
                      isStreaming: false,
                    }
                  : m
              )
            );
          },
          onError: (detail) => {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId
                  ? {
                      ...m,
                      content: `Sorry, something went wrong: ${detail}`,
                      isStreaming: false,
                    }
                  : m
              )
            );
          },
        }
      );
    } catch (err) {
      const msg =
        err instanceof Error
          ? err.message
          : "Could not get a response right now.";
      setMessages((prev) =>
        prev.map((m) =>
          m.id === assistantId
            ? { ...m, content: msg, isStreaming: false }
            : m
        )
      );
    } finally {
      setSending(false);
    }
  };

  const handleFeedback = async (
    msgId: string,
    traceId: string,
    vote: "up" | "down"
  ) => {
    setMessages((prev) =>
      prev.map((m) => (m.id === msgId ? { ...m, feedback: vote } : m))
    );
    try {
      await submitFeedback(traceId, vote === "up" ? 1 : 0);
    } catch {
      // non-blocking
    }
  };

  const starterPrompts = managerId ? SQUAD_PROMPTS : GENERAL_PROMPTS;

  return (
    <div className="flex h-full flex-col overflow-hidden rounded-2xl border border-white/10 bg-slate-950/80 shadow-2xl backdrop-blur-sm">
      {/* Chat Header */}
      <div className="flex items-center justify-between border-b border-white/10 bg-slate-950/90 px-4 py-3">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-emerald-500/15 ring-1 ring-emerald-400/30">
            <Sparkles className="h-4 w-4 text-emerald-400" />
          </div>
          <div>
            <h2 className="text-sm font-bold text-white">FPL Scout Chat</h2>
            <p className="text-xs text-slate-400">
              {teamName
                ? `Personalised for ${teamName}`
                : "Ask about transfers, captaincy, fixtures, or differentials"}
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={() => {
            setMessages([]);
            setThreadId(undefined);
          }}
          className="inline-flex items-center gap-1.5 rounded-xl border border-white/10 px-3 py-1.5 text-xs text-slate-300 transition hover:bg-white/10 hover:text-white"
        >
          <RotateCcw className="h-3.5 w-3.5" /> New Chat
        </button>
      </div>

      {/* Messages Area */}
      <div className="flex-1 space-y-4 overflow-y-auto p-4">
        {messages.length === 0 && (
          <div className="mx-auto max-w-xl space-y-4 pt-6">
            <div className="text-center">
              <h3 className="text-base font-semibold text-white">
                {teamName
                  ? `Ready to scout for ${teamName}`
                  : "How can I help with your Gameweek?"}
              </h3>
              <p className="mt-1 text-xs text-slate-400">
                Pick a starter question below or ask anything about Premier
                League players and fixtures.
              </p>
            </div>
            <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
              {starterPrompts.map((q) => (
                <button
                  key={q}
                  type="button"
                  onClick={() => sendMessage(q)}
                  className="rounded-xl border border-white/10 bg-slate-900/75 p-3.5 text-left text-xs leading-relaxed text-slate-200 transition hover:-translate-y-0.5 hover:border-emerald-400/50 hover:bg-slate-900"
                >
                  {q}
                </button>
              ))}
            </div>
          </div>
        )}

        {messages.map((m) => (
          <div
            key={m.id}
            className={`flex flex-col ${
              m.role === "user" ? "items-end" : "items-start"
            }`}
          >
            <div
              className={`rounded-2xl px-4 py-3 text-sm leading-relaxed ${
                m.role === "user"
                  ? "max-w-[85%] bg-gradient-to-r from-emerald-400 to-teal-400 font-medium text-slate-950 shadow-md shadow-emerald-500/15"
                  : "w-full max-w-[96%] border border-white/10 bg-slate-900/90 text-slate-100 shadow-lg"
              }`}
            >
              {m.role === "assistant" && m.isStreaming && (
                <div className="flex items-center gap-2 text-xs text-emerald-300">
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  <span>{m.currentStepLabel || "Scouting..."}</span>
                </div>
              )}

              {m.content && m.role === "user" && (
                <p className="whitespace-pre-wrap">{m.content}</p>
              )}

              {m.content && m.role === "assistant" && (
                <div className="space-y-2.5 text-sm leading-relaxed">
                  <ReactMarkdown
                    remarkPlugins={[remarkGfm]}
                    components={{
                      h1: ({ children }) => (
                        <h1 className="mt-3 text-base font-bold text-white first:mt-0">
                          {children}
                        </h1>
                      ),
                      h2: ({ children }) => (
                        <h2 className="mt-3 border-b border-white/10 pb-1 text-sm font-bold text-emerald-300 first:mt-0">
                          {children}
                        </h2>
                      ),
                      h3: ({ children }) => (
                        <h3 className="mt-2.5 text-sm font-semibold text-cyan-300 first:mt-0">
                          {children}
                        </h3>
                      ),
                      p: ({ children }) => (
                        <p className="text-slate-200">{children}</p>
                      ),
                      ul: ({ children }) => (
                        <ul className="list-disc space-y-1 pl-5 text-slate-200">
                          {children}
                        </ul>
                      ),
                      ol: ({ children }) => (
                        <ol className="list-decimal space-y-1 pl-5 text-slate-200">
                          {children}
                        </ol>
                      ),
                      li: ({ children }) => (
                        <li className="leading-relaxed">{children}</li>
                      ),
                      strong: ({ children }) => (
                        <strong className="font-semibold text-white">
                          {children}
                        </strong>
                      ),
                      blockquote: ({ children }) => (
                        <blockquote className="border-l-2 border-emerald-400/70 bg-slate-950/60 py-1 pl-3 italic text-slate-300">
                          {children}
                        </blockquote>
                      ),
                      hr: () => <hr className="my-3 border-white/10" />,
                      table: ({ children }) => (
                        <div className="my-2 overflow-x-auto rounded-xl border border-white/10">
                          <table className="w-full border-collapse text-left text-xs">
                            {children}
                          </table>
                        </div>
                      ),
                      thead: ({ children }) => (
                        <thead className="bg-slate-950/90 text-[11px] uppercase tracking-wider text-slate-300">
                          {children}
                        </thead>
                      ),
                      tbody: ({ children }) => (
                        <tbody className="divide-y divide-white/5">
                          {children}
                        </tbody>
                      ),
                      tr: ({ children }) => (
                        <tr className="transition hover:bg-white/5">
                          {children}
                        </tr>
                      ),
                      th: ({ children }) => (
                        <th className="whitespace-nowrap px-3 py-2 font-semibold">
                          {children}
                        </th>
                      ),
                      td: ({ children }) => (
                        <td className="whitespace-nowrap px-3 py-2 text-slate-200">
                          {children}
                        </td>
                      ),
                      code: ({ children, className }) => {
                        const isBlock = Boolean(className);
                        return isBlock ? (
                          <code className="block overflow-x-auto rounded-lg bg-slate-950 p-3 font-mono text-xs text-emerald-300">
                            {children}
                          </code>
                        ) : (
                          <code className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-xs text-cyan-300">
                            {children}
                          </code>
                        );
                      },
                    }}
                  >
                    {m.content}
                  </ReactMarkdown>
                </div>
              )}

              {m.role === "assistant" && !m.isStreaming && m.traceId && (
                <div className="mt-3 flex items-center justify-end gap-1.5 border-t border-white/5 pt-2">
                  <span className="mr-1 text-[11px] text-slate-500">
                    Helpful?
                  </span>
                  <button
                    type="button"
                    onClick={() => handleFeedback(m.id, m.traceId!, "up")}
                    className={`rounded-lg p-1.5 transition hover:bg-white/10 ${
                      m.feedback === "up"
                        ? "text-emerald-400"
                        : "text-slate-500"
                    }`}
                    title="Yes, helpful"
                  >
                    <ThumbsUp className="h-3.5 w-3.5" />
                  </button>
                  <button
                    type="button"
                    onClick={() => handleFeedback(m.id, m.traceId!, "down")}
                    className={`rounded-lg p-1.5 transition hover:bg-white/10 ${
                      m.feedback === "down"
                        ? "text-rose-400"
                        : "text-slate-500"
                    }`}
                    title="Not helpful"
                  >
                    <ThumbsDown className="h-3.5 w-3.5" />
                  </button>
                </div>
              )}
            </div>
          </div>
        ))}
        <div ref={bottomRef} />
      </div>

      {/* Input Bar */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          sendMessage(input);
        }}
        className="flex items-center gap-2 border-t border-white/10 bg-slate-950/90 p-3"
      >
        <input
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Ask about transfers, captaincy, form, or upcoming fixtures..."
          className="flex-1 rounded-xl border border-white/10 bg-slate-900 px-3.5 py-2.5 text-sm text-white placeholder-slate-400 transition focus:border-emerald-400/70 focus:outline-none focus:ring-2 focus:ring-emerald-400/20"
        />
        <button
          type="submit"
          disabled={sending || !input.trim()}
          className="inline-flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-r from-emerald-400 to-teal-400 text-slate-950 shadow-md shadow-emerald-500/20 transition hover:brightness-110 disabled:opacity-40"
        >
          {sending ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <Send className="h-4 w-4" />
          )}
        </button>
      </form>
    </div>
  );
}
