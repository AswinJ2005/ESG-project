import { useEffect, useRef, useState } from "react";
import { Paperclip, Send, Sparkles, Globe, Trash2, FileText, ArrowUpRight, Upload, Loader2, CheckCircle2 } from "lucide-react";
import { api, ChatMessageItem, SourceItem } from "../api/client";

interface Props {
  workspaceId: string;
  sources: SourceItem[];
  uploadingFile: string | null;
  uploadError: string | null;
  uploadSeq: number;
  onUploadFile: (file: File) => Promise<void>;
  onNavigate: (tab: string) => void;
  onRefresh: () => Promise<void>;
}

function FormattedReply({ text }: { text: string }) {
  const cleanText = text.replace(/\*\*/g, "");
  const lines = cleanText.split("\n");
  return (
    <div className="space-y-2 text-sm text-slate-100 leading-relaxed">
      {lines.map((raw, idx) => {
        const line = raw.trim();
        if (!line) return <div key={idx} className="h-1" />;
        if (line.startsWith("- ") || line.startsWith("• ")) {
          return (
            <div key={idx} className="flex items-start gap-2.5 pl-1">
              <span className="w-1.5 h-1.5 rounded-full bg-[#20D9C0] mt-2 shrink-0" />
              <span className="text-slate-200">{line.slice(2)}</span>
            </div>
          );
        }
        return (
          <p key={idx} className={idx === 0 ? "text-white font-medium" : "text-slate-200"}>
            {line}
          </p>
        );
      })}
    </div>
  );
}

const DOC_STARTER_PROMPTS = [
  "Summarize my uploaded ESG document and show exact data table",
  "What are the Scope 1, 2 & 3 GHG emissions in this report?",
  "Check BRSR, GRI & ESRS compliance findings",
  "Are there any conflicting numbers in the uploaded files?",
  "What renewable energy, water & waste targets are disclosed?",
  "Run all 12 AI agents on my uploaded files",
];

const UPLOAD_STEPS = [
  "Uploading ESG document",
  "Parsing pages, tables, OCR & metrics",
  "Computing Scope 1/2/3 math & RAG index",
  "Running 12-agent audit & exact data table",
];

export default function ChatPage({
  workspaceId,
  sources,
  uploadingFile,
  uploadError,
  uploadSeq,
  onUploadFile,
  onNavigate,
  onRefresh,
}: Props) {
  const [messages, setMessages] = useState<ChatMessageItem[]>([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [scraping, setScraping] = useState(false);
  const [uploadElapsed, setUploadElapsed] = useState(0);
  const [showUrlBar, setShowUrlBar] = useState(false);
  const [urlInput, setUrlInput] = useState("");
  const [expandedCite, setExpandedCite] = useState<string | null>(null);
  const endRef = useRef<HTMLDivElement | null>(null);

  const isUploading = Boolean(uploadingFile) || scraping;

  const loadHistory = async () => {
    try {
      const hist = await api.getChatHistory(workspaceId);
      setMessages(hist);
    } catch {
      setMessages([]);
    }
  };

  useEffect(() => {
    void loadHistory();
  }, [workspaceId, uploadSeq]);

  useEffect(() => {
    if (!uploadingFile) {
      setUploadElapsed(0);
      return;
    }
    setUploadElapsed(1);
    const timer = setInterval(() => setUploadElapsed((s) => s + 1), 1000);
    return () => clearInterval(timer);
  }, [uploadingFile]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, sending, uploadingFile]);

  const sendPrompt = async (text: string) => {
    const clean = text.trim();
    if (!clean || sending) return;
    setInput("");

    const tempUser: ChatMessageItem = {
      id: `tmp-${Date.now()}`,
      role: "user",
      content: clean,
      citations: [],
      agents_used: [],
      cards: [],
      created_at: new Date().toISOString(),
    };
    setMessages((prev) => [...prev, tempUser]);
    setSending(true);

    try {
      const reply = await api.sendChatMessage(workspaceId, clean);
      setMessages((prev) => [...prev.filter((m) => m.id !== tempUser.id), { ...tempUser, id: `u-${Date.now()}` }, reply]);
      await onRefresh();
    } catch (err) {
      setMessages((prev) => [
        ...prev,
        {
          id: `err-${Date.now()}`,
          role: "assistant",
          content: `Could not process request: ${String(err)}`,
          citations: [],
          agents_used: [],
          cards: [],
          created_at: new Date().toISOString(),
        },
      ]);
    } finally {
      setSending(false);
    }
  };

  const handleAttachFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    await onUploadFile(file);
  };

  const handleScrapeInChat = async () => {
    if (!urlInput.trim()) return;
    setScraping(true);
    const target = urlInput.trim();
    setUrlInput("");
    setShowUrlBar(false);
    try {
      await api.scrapeUrl(workspaceId, target, 2);
      await onRefresh();
      await sendPrompt(`I just scraped ${target}. Summarize what ESG disclosures were found.`);
    } catch (err) {
      setMessages((prev) => [
        ...prev,
        {
          id: `url-err-${Date.now()}`,
          role: "assistant",
          content: `Web scraping note: ${String(err)}`,
          citations: [],
          agents_used: [],
          cards: [],
          created_at: new Date().toISOString(),
        },
      ]);
    } finally {
      setScraping(false);
    }
  };

  const handleClear = async () => {
    await api.clearChatHistory(workspaceId);
    setMessages([]);
  };

  return (
    <div className="max-w-4xl mx-auto flex flex-col h-[calc(100vh-7.2rem)]">
      {/* Uploaded Files Context Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 mb-3 px-1">
        <div className="flex flex-wrap items-center gap-2 text-xs text-slate-400">
          <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-[#9275FF]/15 text-[#9275FF] font-medium">
            <Sparkles className="w-3.5 h-3.5" /> ESG AI Copilot
          </span>
          {sources.length === 0 ? (
            <span>No document uploaded yet — upload any ESG report to start</span>
          ) : (
            sources.slice(0, 3).map((s) => (
              <span key={s.id} className="px-2.5 py-0.5 rounded-full bg-[#172640] border border-white/10 text-slate-200">
                {s.title} · {s.metrics_count} metrics
              </span>
            ))
          )}
        </div>
        {messages.length > 0 && (
          <button
            onClick={handleClear}
            className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs text-slate-400 hover:text-white hover:bg-white/[0.06]"
          >
            <Trash2 className="w-3.5 h-3.5" /> Clear chat
          </button>
        )}
      </div>

      {/* Scrollable Conversation Area */}
      <div className="flex-1 overflow-y-auto space-y-5 pr-1 pb-4">
        {uploadError && (
          <div className="p-3.5 rounded-xl bg-rose-500/15 border border-rose-400/30 text-xs text-rose-200">
            {uploadError}
          </div>
        )}

        {messages.length === 0 && !uploadingFile ? (
          <div className="h-full flex flex-col items-center justify-center text-center px-4 py-6">
            <div className="w-14 h-14 rounded-2xl bg-gradient-to-br from-[#20D9C0] to-[#9275FF] text-[#0B1020] flex items-center justify-center font-extrabold text-lg cyan-glow mb-4">
              AI
            </div>
            {sources.length === 0 ? (
              <>
                <h2 className="text-xl font-bold text-white tracking-tight">Upload any ESG report to analyze</h2>
                <p className="text-sm text-slate-400 mt-1.5 max-w-lg">
                  Attach any company&apos;s ESG, BRSR, GRI, IFRS S2, or Sustainability document (PDF, Excel, Word, Scanned Invoice, or CSV). All tables, math, and Q&amp;A come strictly from your uploaded file.
                </p>

                <label className="mt-5 inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-[#20D9C0] text-[#0B1020] text-xs font-bold cyan-glow cursor-pointer hover:brightness-110 transition-all">
                  <Upload className="w-4 h-4" />
                  <span>Upload ESG Document</span>
                  <input type="file" accept=".pdf,.xlsx,.xlsm,.docx,.png,.jpg,.jpeg,.txt,.csv" className="hidden" onChange={handleAttachFile} disabled={isUploading || sending} />
                </label>

                <div className="mt-6 w-full max-w-2xl space-y-2 text-left">
                  <div className="text-xs font-semibold text-slate-400 text-center">Sample questions you can ask once your report is uploaded:</div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                    {DOC_STARTER_PROMPTS.slice(0, 4).map((p) => (
                      <div key={p} className="px-3.5 py-2.5 rounded-xl glass-card text-xs text-slate-300 border border-white/[0.06]">
                        {p}
                      </div>
                    ))}
                  </div>
                </div>
              </>
            ) : (
              <>
                <h2 className="text-xl font-bold text-white tracking-tight">Analyze your uploaded ESG document</h2>
                <p className="text-sm text-slate-400 mt-1.5 max-w-lg">
                  Ready to analyze {sources.map((s) => s.title).join(", ")}. Ask a suggested question below or type any custom query.
                </p>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 mt-6 w-full max-w-2xl">
                  {DOC_STARTER_PROMPTS.map((p) => (
                    <button
                      key={p}
                      onClick={() => void sendPrompt(p)}
                      className="text-left px-4 py-3 rounded-xl glass-card hover:border-[#20D9C0]/40 text-xs text-slate-200 hover:text-white transition-all"
                    >
                      {p}
                    </button>
                  ))}
                </div>
              </>
            )}
          </div>
        ) : (
          messages.map((m) => (
            <div key={m.id} className={`flex ${m.role === "user" ? "justify-end" : "justify-start"}`}>
              {m.role === "user" ? (
                <div className="max-w-xl px-4 py-3 rounded-2xl bg-[#20D9C0]/15 border border-[#20D9C0]/30 text-sm text-white">
                  {m.content}
                </div>
              ) : (
                <div className="w-full max-w-3xl glass-card rounded-2xl p-5 space-y-3.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className="w-6 h-6 rounded-lg bg-[#9275FF]/25 text-[#9275FF] flex items-center justify-center text-xs font-bold">
                        AI
                      </span>
                      <span className="text-xs font-semibold text-white">Impactree ESG Copilot</span>
                    </div>
                    {m.agents_used.length > 0 && (
                      <div className="flex flex-wrap gap-1.5">
                        {m.agents_used.map((ag) => (
                          <span key={ag} className="px-2 py-0.5 rounded-full bg-[#9275FF]/15 text-[#9275FF] text-xs">
                            {ag}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>

                  <FormattedReply text={m.content} />

                  {m.cards?.map((card, idx) => (
                    <div key={idx} className="p-3.5 rounded-xl bg-[#0B1020]/65 border border-white/[0.08] space-y-2.5">
                      <div className="flex items-center justify-between">
                        <span className="text-xs font-semibold text-[#B8F36B]">{card.title}</span>
                        {!card.suggestions && (
                          <button
                            onClick={() => onNavigate("math")}
                            className="inline-flex items-center gap-1 text-xs text-[#20D9C0] hover:underline"
                          >
                            Open Math &amp; Audit <ArrowUpRight className="w-3 h-3" />
                          </button>
                        )}
                      </div>

                      {card.columns && card.rows && (
                        <div className="overflow-x-auto rounded-lg border border-white/[0.07]">
                          <table className="w-full text-left border-collapse text-xs">
                            <thead>
                              <tr className="bg-[#121C32] border-b border-white/[0.08] text-slate-300">
                                {card.columns.map((col, cIdx) => (
                                  <th key={cIdx} className="py-2 px-3 font-semibold whitespace-nowrap">{col}</th>
                                ))}
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-white/[0.05]">
                              {card.rows.map((row, rIdx) => (
                                <tr key={rIdx} className="hover:bg-white/[0.03]">
                                  {row.map((cell, cellIdx) => (
                                    <td
                                      key={cellIdx}
                                      className={`py-2 px-3 ${
                                        cellIdx === 0
                                          ? "font-medium text-white"
                                          : cellIdx === 1
                                          ? "text-[#20D9C0] font-semibold tabular-nums whitespace-nowrap"
                                          : cellIdx === row.length - 1
                                          ? "font-mono text-slate-400"
                                          : "text-slate-300"
                                      }`}
                                    >
                                      {cell}
                                    </td>
                                  ))}
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      )}

                      {card.items && card.items.length > 0 && (
                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                          {card.items.map((it, j) => (
                            <div key={j} className="p-2.5 rounded-lg bg-[#121C32]/80 border border-white/[0.05] text-xs">
                              <div className="text-slate-400">{it.label}</div>
                              <div className="text-white font-medium mt-0.5">{it.value}</div>
                            </div>
                          ))}
                        </div>
                      )}

                      {card.suggestions && card.suggestions.length > 0 && (
                        <div className="flex flex-wrap gap-2">
                          {card.suggestions.map((sq) => (
                            <button
                              key={sq}
                              onClick={() => void sendPrompt(sq)}
                              disabled={sending || isUploading}
                              className="text-left px-3 py-1.5 rounded-lg bg-[#172640] hover:border-[#20D9C0]/50 border border-white/10 text-xs text-slate-200 hover:text-white transition-all"
                            >
                              {sq}
                            </button>
                          ))}
                        </div>
                      )}
                    </div>
                  ))}

                  {m.citations?.length > 0 && (
                    <div className="pt-2 border-t border-white/[0.07] space-y-2">
                      <div className="text-xs text-slate-400">Verified Citations (click to inspect snippet):</div>
                      <div className="flex flex-wrap gap-1.5">
                        {m.citations.map((c, i) => {
                          const key = `${m.id}-${i}`;
                          const open = expandedCite === key;
                          return (
                            <button
                              key={key}
                              onClick={() => setExpandedCite(open ? null : key)}
                              className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs font-mono transition-colors ${
                                open
                                  ? "bg-[#20D9C0] text-[#0B1020] font-semibold"
                                  : "bg-[#0B1020]/70 border border-white/10 text-[#20D9C0] hover:border-[#20D9C0]/50"
                              }`}
                            >
                              <FileText className="w-3 h-3" />
                              {c.ref}
                            </button>
                          );
                        })}
                      </div>
                      {m.citations.map((c, i) =>
                        expandedCite === `${m.id}-${i}` ? (
                          <div key={`snip-${i}`} className="p-3 rounded-xl bg-[#0B1020]/80 border border-[#20D9C0]/30 text-xs text-slate-300">
                            <div className="font-semibold text-[#B8F36B] mb-1">
                              {c.source} · {c.tier} evidence · RRF {c.score}
                            </div>
                            {c.snippet}
                          </div>
                        ) : null
                      )}
                    </div>
                  )}

                  {/* Quick Jump Actions inside Chatbot Reply */}
                  <div className="flex flex-wrap gap-2 pt-1">
                    <button onClick={() => onNavigate("overview")} className="px-2.5 py-1 rounded-lg bg-white/[0.05] hover:bg-white/[0.1] text-xs text-slate-300">Overview</button>
                    <button onClick={() => onNavigate("docs")} className="px-2.5 py-1 rounded-lg bg-white/[0.05] hover:bg-white/[0.1] text-xs text-slate-300">Doc &amp; Questions</button>
                    <button onClick={() => onNavigate("math")} className="px-2.5 py-1 rounded-lg bg-white/[0.05] hover:bg-white/[0.1] text-xs text-slate-300">Math</button>
                    <button onClick={() => onNavigate("agents")} className="px-2.5 py-1 rounded-lg bg-white/[0.05] hover:bg-white/[0.1] text-xs text-slate-300">Agent &amp; Report</button>
                  </div>
                </div>
              )}
            </div>
          ))
        )}

        {uploadingFile && (
          <div className="glass-card rounded-2xl p-5 max-w-2xl border border-[#20D9C0]/40 space-y-3 cyan-glow">
            <div className="flex items-center justify-between gap-3">
              <div className="flex items-center gap-2.5">
                <Loader2 className="w-5 h-5 text-[#20D9C0] animate-spin shrink-0" />
                <div>
                  <div className="text-sm font-bold text-white">Uploading &amp; Analyzing {uploadingFile}</div>
                  <div className="text-xs text-slate-400">Extracting text, tables, OCR &amp; exact ESG metrics ({uploadElapsed}s)</div>
                </div>
              </div>
              <span className="px-2.5 py-0.5 rounded-full bg-[#20D9C0]/15 text-[#20D9C0] text-xs font-semibold">Processing</span>
            </div>

            <div className="h-2 w-full rounded-full bg-[#0B1020] overflow-hidden">
              <div
                className="h-full bg-gradient-to-r from-[#20D9C0] to-[#9275FF] transition-all duration-700"
                style={{ width: `${Math.min(92, 22 + uploadElapsed * 6)}%` }}
              />
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs">
              {UPLOAD_STEPS.map((st, idx) => {
                const activeStep = Math.min(3, Math.floor(uploadElapsed / 3));
                const done = idx < activeStep;
                const active = idx === activeStep;
                return (
                  <div
                    key={st}
                    className={`p-2 rounded-lg border flex items-center gap-1.5 ${
                      done
                        ? "bg-[#B8F36B]/10 border-[#B8F36B]/30 text-[#B8F36B]"
                        : active
                        ? "bg-[#20D9C0]/10 border-[#20D9C0]/40 text-[#20D9C0]"
                        : "bg-[#0B1020]/50 border-white/[0.06] text-slate-400"
                    }`}
                  >
                    {done ? <CheckCircle2 className="w-3.5 h-3.5 shrink-0" /> : active ? <Loader2 className="w-3.5 h-3.5 animate-spin shrink-0" /> : <span className="w-2 h-2 rounded-full bg-slate-600 shrink-0" />}
                    <span className="truncate">{st}</span>
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {sending && !uploadingFile && (
          <div className="glass-card rounded-2xl p-4 max-w-md text-xs text-[#20D9C0] flex items-center gap-2.5">
            <Loader2 className="w-4 h-4 animate-spin shrink-0" />
            Agents are analyzing your uploaded reports...
          </div>
        )}
        <div ref={endRef} />
      </div>

      {/* Persistent Quick Suggested Questions Bar when document uploaded */}
      {sources.length > 0 && messages.length > 0 && !uploadingFile && (
        <div className="mb-2 flex items-center gap-1.5 overflow-x-auto pb-1">
          <span className="text-xs text-slate-400 shrink-0 mr-1">Suggested:</span>
          {DOC_STARTER_PROMPTS.slice(0, 4).map((q) => (
            <button
              key={q}
              onClick={() => void sendPrompt(q)}
              disabled={sending || isUploading}
              className="px-2.5 py-1 rounded-full bg-[#172640] hover:border-[#20D9C0]/50 border border-white/10 text-xs text-slate-200 hover:text-white whitespace-nowrap shrink-0 transition-all"
            >
              {q}
            </button>
          ))}
        </div>
      )}

      {showUrlBar && (
        <div className="mb-2 p-2.5 rounded-xl glass-card flex items-center gap-2">
          <input
            type="text"
            value={urlInput}
            onChange={(e) => setUrlInput(e.target.value)}
            placeholder="Paste sustainability webpage URL (e.g., https://company.com/esg)"
            className="flex-1 bg-[#0B1020]/80 border border-white/10 rounded-lg px-3 py-1.5 text-xs text-white focus:outline-none focus:border-[#20D9C0]"
          />
          <button
            onClick={() => void handleScrapeInChat()}
            disabled={isUploading}
            className="px-3 py-1.5 rounded-lg bg-[#9275FF] text-white text-xs font-semibold"
          >
            Scrape
          </button>
        </div>
      )}

      {/* Composer */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void sendPrompt(input);
        }}
        className="glass-card rounded-2xl p-2.5 flex items-center gap-2 border border-white/10 focus-within:border-[#20D9C0]/50"
      >
        <label
          title="Upload ESG PDF, Excel, Word, Image, or CSV"
          className="p-2.5 rounded-xl text-slate-300 hover:text-[#20D9C0] hover:bg-white/[0.06] cursor-pointer transition-colors"
        >
          <Paperclip className="w-4 h-4" />
          <input type="file" accept=".pdf,.xlsx,.xlsm,.docx,.png,.jpg,.jpeg,.txt,.csv" className="hidden" onChange={handleAttachFile} disabled={isUploading || sending} />
        </label>

        <button
          type="button"
          title="Scrape sustainability URL"
          onClick={() => setShowUrlBar((v) => !v)}
          className={`p-2.5 rounded-xl transition-colors ${
            showUrlBar ? "bg-[#9275FF]/20 text-[#9275FF]" : "text-slate-300 hover:text-[#9275FF] hover:bg-white/[0.06]"
          }`}
        >
          <Globe className="w-4 h-4" />
        </button>

        <input
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          disabled={sending || isUploading}
          placeholder={isUploading ? `Uploading & analyzing ${uploadingFile || "file"}...` : "Ask a question about your uploaded ESG report..."}
          className="flex-1 bg-transparent px-2 py-2 text-sm text-white placeholder-slate-400 focus:outline-none"
        />

        <button
          type="submit"
          disabled={!input.trim() || sending || isUploading}
          className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-[#20D9C0] text-[#0B1020] text-xs font-bold cyan-glow hover:brightness-110 disabled:opacity-40"
        >
          <Send className="w-3.5 h-3.5" />
          Send
        </button>
      </form>
    </div>
  );
}
