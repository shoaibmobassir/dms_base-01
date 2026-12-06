import { useCallback, useEffect, useRef, useState } from "react";
import { keys } from "@/lib/keys";
import { useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type PlaybookChoice, createSession, deleteSession, getSession, listModels, listSessions, listSuggestions, previewPlan, renameSession, updateSession } from "@/api/chat";
import type { PlanChoices, PlanForum, PlanMode, TurnPlan } from "@/api/types";
import { ForumChip, MODES, WebChip } from "@/components/chat/PlanChips";
import type { Attachment, ChatSession, Citation } from "@/api/types";
import { CitationDocumentPanel, type PanelSource, sourceFromCitation } from "@/components/chat/CitationDocumentPanel";
import { HistoryPane } from "@/components/chat/HistoryPane";
import type { MatterChoice } from "@/components/chat/MatterScopePicker";
import { ContextChip, ContextPicker, type ContextTab, type ScopePick, visibleContextTabs } from "@/components/chat/ContextPicker";
import { useSurface } from "@/api/surface";
import { usePlaybooks } from "@/api/playbooks";
import type { MatterOption } from "@/components/common/MatterPicker";
import { fileProblem, isZip, uploadToMatter } from "@/api/uploads";
import { useMatter } from "@/api/resources";
import { errorText } from "@/components/chat/MessageParts";
import { Icon } from "@/components/common/primitives";
import { downloadFile } from "@/api/client";
import { attachmentKey, pageAttachment } from "@/lib/pageDrag";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuSub, DropdownMenuSubContent, DropdownMenuSubTrigger, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { useApp } from "@/context/AppContext";
import { useMediaQuery } from "@/lib/use-media-query";
import { conversationAsMarkdown, downloadText, safeFilename } from "@/lib/exportConversation";
import { cn } from "@/lib/utils";
import { Briefcase, Building2, Check, FileText, FolderKanban, Globe2, History, Library, PenLine, Plus, Sparkles, Users, X } from "lucide-react";
import { toast } from "sonner";
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import { ThreadSources } from "@/components/chat/ThreadSources";
import { EmptyThread } from "@/components/chat/EmptyThread";
import { JumpToLatest, ThreadMessages, useThreadScroll } from "@/components/chat/AssistantThread";
import { useAssistantTurns } from "@/components/chat/useAssistantTurns";
import { Composer } from "@/components/chat/Composer";
import { RunPromptDialog, type RunnablePrompt } from "@/components/library/RunDialogs";
import { ModeToggle, type ChatMode } from "@/components/chat/ModeToggle";
import { askedAsSearch } from "@/components/chat/chatTypes";
import { useQuestionIdeas } from "@/api/ask";
import { apiFetch } from "@/api/client";
import type { Playbook } from "@/api/playbooks";
import { MatterForUpload } from "@/components/chat/MatterForUpload";

export function ChatPage() {
  const { sessionId } = useParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { identityKey, toast: appToast } = useApp();

  const sessionsKey = [identityKey, "chat-sessions"];
  const sessions = useQuery({ queryKey: sessionsKey, queryFn: listSessions, enabled: !!identityKey });
  const models = useQuery({ queryKey: ["chat-models"], queryFn: listModels, staleTime: Infinity });
  const suggestions = useQuery({ queryKey: [identityKey, "chat-suggestions"], queryFn: listSuggestions, enabled: !!identityKey });

  const refreshSessions = useCallback(() => queryClient.invalidateQueries({ queryKey: sessionsKey }), [queryClient, sessionsKey]);
  const turns = useAssistantTurns({ onTitle: () => void refreshSessions(), onSettled: () => void refreshSessions() });
  const { messages, setMessages, streaming } = turns;
  const [loadedSession, setLoadedSession] = useState<ChatSession | null>(null);
  // Matter chosen before the first message creates the conversation.
  const [pendingMatter, setPendingMatter] = useState<MatterChoice | null>(null);
  // Chips the lawyer changed since the last message (plan 38). They go with the next message, after which the
  // server keeps them as the conversation's choices (``plan_choices``) until set back to Auto.
  const [pendingPlan, setPendingPlan] = useState<PlanChoices>({});
  // What the Assistant would do with the question being typed, so the chips show it before sending.
  const [preview, setPreview] = useState<TurnPlan | null>(null);
  const [typed, setTyped] = useState("");
  // A playbook chosen with "/" or a quick action, sent with the next message (plan 38).
  const [chosenPlaybook, setChosenPlaybook] = useState<PlaybookChoice | null>(null);
  const [loadingThread, setLoadingThread] = useState(false);
  const [model, setModel] = useState<string | undefined>(undefined);
  const scroll = useThreadScroll(messages);
  const skipLoadRef = useRef<string | null>(null);

  // Search (the firm's records, with sources) or Assistant (drafting and review). The choice is remembered; a
  // reopened conversation carries on the way its last question was asked.
  const surfaceFlags = useSurface();
  const canSearch = surfaceFlags.ask;
  const [searchParams, setSearchParams] = useSearchParams();
  // Something handed over from elsewhere in the product (documents, a page, a skill, a matter, a request) is work
  // for the Assistant unless the address says it is a search.
  const here = useLocation();
  const arrived = here.state as { handoff?: unknown } | null;
  const handsOverWork = !!arrived?.handoff || ["doc", "skill", "matter", "q"].some((k) => searchParams.has(k));
  const askedMode = searchParams.get("mode");
  const [chosenModeOfWork, setModeOfWork] = useState<ChatMode>(() => {
    if (askedMode === "search" || askedMode === "assistant") return askedMode;
    if (handsOverWork) return "assistant";
    try {
      return window.localStorage.getItem("chat.mode") === "assistant" ? "assistant" : "search";
    } catch {
      return "search";
    }
  });
  const workMode: ChatMode = canSearch ? chosenModeOfWork : "assistant";
  const searching = workMode === "search";
  const changeWorkMode = useCallback((next: ChatMode) => {
    setModeOfWork(next);
    try {
      window.localStorage.setItem("chat.mode", next);
    } catch {
      // storage unavailable
    }
  }, []);
  const ideas = useQuestionIdeas(4);
  useEffect(() => {
    if (askedMode === "assistant") changeWorkMode("assistant");
    else if (!askedMode && handsOverWork) setModeOfWork("assistant");
  }, [askedMode, handsOverWork, changeWorkMode]);

  useEffect(() => {
    const def = models.data?.models.find((m) => m.default) ?? models.data?.models[0];
    if (def && !model) setModel(def.id);
  }, [models.data, model]);

  // Load the thread when the selected session changes.
  useEffect(() => {
    if (!sessionId) {
      setMessages([]);
      return;
    }
    if (skipLoadRef.current === sessionId) {
      skipLoadRef.current = null;
      return;
    }
    let cancelled = false;
    scroll.stick();
    setLoadingThread(true);
    getSession(sessionId)
      .then((d) => {
        if (cancelled) return;
        setLoadedSession(d.session);
        setMessages(
          d.messages.map((m) => ({
            ...m,
            status: m.events?.some((e) => e.type === "stopped") ? "stopped" : undefined,
          })),
        );
        const asked = [...d.messages].reverse().find((m) => m.role === "user");
        if (asked) setModeOfWork(askedAsSearch(asked) ? "search" : "assistant");
      })
      .catch(() => {
        if (!cancelled) {
          appToast("That conversation is not available.");
          navigate("/chat", { replace: true });
        }
      })
      .finally(() => !cancelled && setLoadingThread(false));
    return () => {
      cancelled = true;
    };
  }, [sessionId, navigate, appToast, setMessages]);

  // Stop any in-flight answer when leaving the page or switching persona.
  useEffect(() => () => turns.stop(), [identityKey, turns.stop]);

  const [attachments, setAttachments] = useState<Attachment[]>([]);

  const send = async (text: string, files: Attachment[] = attachments, choose: PlanChoices = {}, as: ChatMode = workMode) => {
    const asSearch = as === "search" && canSearch;
    const content = text.trim() || (!asSearch && chosenPlaybook ? `Follow the playbook “${chosenPlaybook.title}”.` : "");
    if (!content || streaming) return;
    const plan = { ...pendingPlan, ...choose };
    if (as !== workMode) changeWorkMode(as);
    // A search takes no attachments: any waiting for the Assistant stay in the box.
    if (!asSearch && files === attachments) setAttachments([]);
    scroll.stick();

    let id = sessionId;
    if (!id) {
      try {
        // Only a model the member picked is sent: otherwise the conversation follows the firm's default (plan 38).
        const firmDefault = models.data?.models.find((m) => m.default)?.id;
        const created = await createSession(model && model !== firmDefault ? model : undefined, pendingMatter?.matter_id);
        setPendingMatter(null);
        id = created.id;
        skipLoadRef.current = id;
        navigate(`/chat/${id}`, { replace: true });
      } catch (err) {
        appToast(err instanceof Error ? err.message : "Could not start a conversation");
        return;
      }
    }
    if (asSearch) {
      const scope = plan.scope && plan.scope.kind !== "attachments" ? { scope: plan.scope } : undefined;
      if ((await turns.search(id, content, scope)) === "done") setPendingPlan(({ scope: _sent, ...rest }) => rest);
      return;
    }
    const playbook = chosenPlaybook ?? undefined;
    setChosenPlaybook(null);
    if ((await turns.ask(id, content, files, plan, playbook)) === "done") {
      // The server saved the chips sent with this message: they are now the conversation's choices.
      setPendingPlan({});
      setPreview(null);
    }
  };

  // The answer paused on questions: continue that same answer with the lawyer's answers (plan 38). If it can no
  // longer continue (a newer message, or already answered elsewhere), the answers go as a new message as before.
  const continueAnswer = async (messageId: string, answers: Record<string, string | string[]>, asText: string, files: Attachment[]) => {
    if (!sessionId || streaming) return;
    scroll.stick();
    if ((await turns.continueAnswer(sessionId, messageId, answers)) === "conflict") void send(asText, files);
  };

  const sessionList = sessions.data ?? [];
  // The history list can lag behind a conversation opened elsewhere (e.g. from a matter page).
  const active = sessionList.find((s) => s.id === sessionId) ?? (loadedSession?.id === sessionId ? loadedSession : undefined);
  const modelOptions = models.data?.models ?? [];

  const savedChoices: PlanChoices = active?.plan_choices ?? {};
  const choice = <K extends "mode" | "forum" | "web">(key: K) => {
    const value = key in pendingPlan ? pendingPlan[key] : savedChoices[key];
    return value && value !== "auto" ? value : null;
  };
  const chosenMode = choice("mode") as PlanMode | null;
  const chosenForum = choice("forum") as PlanForum | null;
  const chosenWeb = choice("web") as "on" | "off" | null;
  const scopeChoice = pendingPlan.scope ?? savedChoices.scope;
  const lastPlan = ([...messages].reverse().find((m) => m.role === "assistant")?.events ?? [])
    .find((e) => e.type === "turn_plan") as unknown as TurnPlan | undefined;
  const shownPlan = preview ?? lastPlan ?? null;

  useEffect(() => {
    const text = typed.trim();
    if (searching || text.length < 8 || streaming) {
      setPreview(null);
      return;
    }
    let live = true;
    const t = setTimeout(() => {
      previewPlan(text, sessionId, pendingPlan, attachments)
        .then((plan) => live && setPreview(plan))
        .catch(() => live && setPreview(null));
    }, 500);
    return () => {
      live = false;
      clearTimeout(t);
    };
  }, [typed, sessionId, pendingPlan, attachments, streaming, searching]);

  // Every document cited in this thread, with the citations that point at it.
  const threadDocs: { documentId: string; title: string; citations: Citation[] }[] = [];
  for (const m of messages) {
    if (m.role !== "assistant") continue;
    for (const c of (m.citations ?? []) as Citation[]) {
      const documentId = String(c.document_id ?? "");
      if (!documentId) continue;
      const doc = threadDocs.find((d) => d.documentId === documentId);
      if (doc) doc.citations.push(c);
      else threadDocs.push({ documentId, title: String(c.title ?? documentId), citations: [c] });
    }
  }

  const isWide = useMediaQuery("(min-width: 1280px)");
  const roomForBoth = useMediaQuery("(min-width: 1680px)");
  const [rightTab, setRightTab] = useState<"document" | "sources" | null>(null);
  // Wide screens dock the history pane and remember it; smaller ones use a sheet that always starts closed.
  const [dockOpen, setDockOpen] = useState(() => {
    try {
      return window.localStorage.getItem("chat.historyOpen") === "1";
    } catch {
      return false;
    }
  });
  const [sheetOpen, setSheetOpen] = useState(false);
  // History and the evidence panel share the width: below 1680px the open panel wins, without changing the saved choice.
  const historyOpen = isWide ? dockOpen && (!rightTab || roomForBoth) : sheetOpen;
  const setHistoryOpen = (open: boolean) => {
    if (!isWide) {
      setSheetOpen(open);
      return;
    }
    if (open && rightTab && !roomForBoth) setRightTab(null);
    setDockOpen(open);
    try {
      window.localStorage.setItem("chat.historyOpen", open ? "1" : "0");
    } catch {
      // storage unavailable
    }
  };

  // "All conversations" links here with ?history=open; matter pages with ?matter=<id>
  // (a new conversation limited to that matter, created when the first message is sent).
  const modeParam = searchParams.get("mode");
  const matterParam = searchParams.get("matter");
  const linkedMatter = useMatter(matterParam ?? "");
  useEffect(() => {
    if (searchParams.get("history") !== "open") return;
    setHistoryOpen(true);
    setSearchParams({}, { replace: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchParams]);
  useEffect(() => {
    const m = linkedMatter.data?.matter;
    if (modeParam === "search" || !matterParam || !m) return;
    setPendingMatter({ matter_id: m.matter_id, matter_code: m.matter_code, title: m.title });
    setSearchParams({}, { replace: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [matterParam, linkedMatter.data]);
  const [source, setSource] = useState<PanelSource | null>(null);
  const [uploading, setUploading] = useState(false);
  // The "+" menu's sheet: which list it shows (matters, clients, projects, library, people, documents).
  const [contextTab, setContextTab] = useState<ContextTab>("documents");
  const [pickerOpen, setPickerOpenState] = useState(false);
  const setPickerOpen = (open: boolean, tab: ContextTab = "documents") => {
    if (open) setContextTab(tab);
    setPickerOpenState(open);
  };
  const surface = useSurface() as unknown as Record<string, boolean>;
  // Skills: the firm's and the lawyer's playbooks, chosen from "+" (or with "/"). How the answer is written is
  // always worked out from the question.
  const skills = usePlaybooks({ kind: "instructions" });
  const [draft, setDraft] = useState<{ text: string; nonce: number }>();
  const nonceRef = useRef(0);
  // The document page hands over the pages the lawyer dragged to the Assistant. With a question sent at once
  // (?send=1) they are that message's attachments, in place of the whole document; otherwise they are attached here
  // and the box is pre-filled.
  const location = useLocation();
  const handedPages = (location.state as { handoff?: { pages?: Attachment[]; prompt?: string } } | null)?.handoff?.pages ?? [];
  useEffect(() => {
    const hand = (location.state as { handoff?: { pages?: Attachment[]; prompt?: string } } | null)?.handoff;
    if (!hand) return;
    if (!handed.current.send) {
      (hand.pages ?? []).forEach((p) => attach(p));
      if (hand.prompt) setDraft({ text: hand.prompt, nonce: Date.now() });
    }
    navigate(location.pathname + location.search, { replace: true, state: null });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [location.state]);
  // Ask the Firm hands a question over with ?q= (and usually ?matter=): pre-fill it, never auto-send.
  const handedQuestion = searchParams.get("q");
  const handedSend = searchParams.get("send") === "1";
  // A document page hands over the document to work on (?doc=&docTitle=): it arrives attached.
  const handedDocs = searchParams.getAll("doc");
  const handedDocTitles = searchParams.getAll("docTitle");
  const handedKey = handedDocs.join(",");
  // A question typed on a document page (?send=1) is sent at once, with that document attached and the
  // conversation limited to its matter. The values are read once: opening the matter clears the URL.
  const handed = useRef({
    q: searchParams.get("q"),
    // A search that arrives by link is sent by the search hand-off below, never also as an Assistant request.
    send: searchParams.get("send") === "1" && searchParams.get("mode") !== "search",
    matter: searchParams.get("matter"),
    files: handedPages.length
      ? handedPages
      : searchParams.getAll("doc").map((id, i) => ({ document_id: id, filename: searchParams.getAll("docTitle")[i] || id })),
  });
  const sentHanded = useRef(false);
  // "Ask the firm" elsewhere in the product arrives as ?mode=search, with the matter or client and perhaps a
  // question, which starts a new conversation. The page may already be open, so this follows the address.
  const searchedFor = useRef("");
  useEffect(() => {
    if (modeParam !== "search" || !canSearch) return;
    const matterId = searchParams.get("matter");
    const m = linkedMatter.data?.matter;
    if (matterId && !m && !linkedMatter.isError) return; // wait for the matter to load
    // Once per arrival: an effect can run again before the address is cleared, and the question must not be sent twice.
    const arrival = `${here.key}${here.search}`;
    if (sessionId || searchedFor.current === arrival) return;
    searchedFor.current = arrival;
    changeWorkMode("search");
    const client = searchParams.get("client");
    const q = searchParams.get("q");
    const matter = matterId && m ? { matter_id: m.matter_id, matter_code: m.matter_code, title: m.title } : null;
    const scope: PlanChoices = client ? { scope: { kind: "client", value: client } } : {};
    setPendingMatter(matter);
    setPendingPlan(scope);
    setSearchParams({}, { replace: true });
    if (q && searchParams.get("send") === "1") void startSearch(q, matter?.matter_id, scope);
    else if (q) setDraft({ text: q, nonce: Date.now() });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [modeParam, searchParams, linkedMatter.data, linkedMatter.isError, sessionId, canSearch]);
  const startSearch = async (question: string, matterId: string | undefined, plan: PlanChoices) => {
    if (streaming) return;
    try {
      const created = await createSession(undefined, matterId);
      skipLoadRef.current = created.id;
      setMessages([]);
      navigate(`/chat/${created.id}`, { replace: true });
      setPendingMatter(null);
      scroll.stick();
      if ((await turns.search(created.id, question, plan)) === "done") setPendingPlan({});
    } catch (err) {
      appToast(err instanceof Error ? err.message : "Could not start a conversation");
    }
  };
  useEffect(() => {
    const h = handed.current;
    if (modeParam === "search" || !h.send || !h.q || sentHanded.current || sessionId) return;
    if (h.matter && !pendingMatter) return; // wait for the matter to load
    sentHanded.current = true;
    void send(h.q, h.files, {}, "assistant");
    setAttachments([]); // they travel with the message; the box starts empty
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pendingMatter, sessionId]);
  useEffect(() => {
    if (modeParam === "search" || !handedQuestion || handedSend) return;
    setDraft({ text: handedQuestion, nonce: Date.now() });
    if (!matterParam) setSearchParams({}, { replace: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [handedQuestion]);

  useEffect(() => {
    if (handedDocs.length === 0 || handed.current.send) return; // a sent question carries its documents itself
    setAttachments((list) => {
      const next = [...list];
      handedDocs.forEach((id, i) => {
        if (!next.some((a) => a.document_id === id)) next.push({ document_id: id, filename: handedDocTitles[i] || id });
      });
      return next;
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [handedKey]);

  // The Library hands over a skill to use (?skill=&skillTitle=&skillVersion=): it arrives chosen for the next message.
  useEffect(() => {
    const id = searchParams.get("skill");
    if (!id) return;
    setChosenPlaybook({ playbook_id: id, title: searchParams.get("skillTitle") || id,
      version: Number(searchParams.get("skillVersion")) || undefined } as PlaybookChoice);
    const next = new URLSearchParams(searchParams);
    ["skill", "skillTitle", "skillVersion"].forEach((k) => next.delete(k));
    setSearchParams(next, { replace: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchParams]);
  // A saved prompt chosen with "/": its questions are filled in, then the request goes into the box.
  const [runPrompt, setRunPrompt] = useState<RunnablePrompt | null>(null);
  const openPrompt = (id: string) =>
    void apiFetch<Playbook>(`/api/playbooks/${encodeURIComponent(id)}`)
      .then((p) => setRunPrompt({ playbook_id: p.playbook_id, title: p.title, summary: p.summary, body_md: p.body_md, asks: p.asks }))
      .catch((err) => appToast(err instanceof Error ? err.message : "The prompt could not be opened"));

  const openSource = (next: Omit<PanelSource, "nonce"> | null) => {
    if (!next) return;
    setSource({ ...next, nonce: ++nonceRef.current });
    setRightTab("document");
  };

  const openCitation = (c?: Citation) => {
    if (!c) return;
    openSource(sourceFromCitation(c, 0));
  };

  const splitRef = useRef<HTMLDivElement>(null);
  const clampPanel = useCallback((w: number) => {
    const total = splitRef.current?.clientWidth ?? window.innerWidth;
    return Math.round(Math.min(Math.max(w, 360), Math.max(360, total - 380)));
  }, []);
  const [panelWidth, setPanelWidth] = useState(() => {
    try {
      const saved = Number(window.localStorage.getItem("chat.panelWidth"));
      if (saved > 0) return saved;
    } catch {
      // storage unavailable
    }
    return Math.round(window.innerWidth * 0.45);
  });
  useEffect(() => {
    try {
      window.localStorage.setItem("chat.panelWidth", String(panelWidth));
    } catch {
      // storage unavailable
    }
  }, [panelWidth]);

  const startResize = (e: React.PointerEvent<HTMLDivElement>) => {
    e.preventDefault();
    const handle = e.currentTarget;
    handle.setPointerCapture(e.pointerId);
    const right = splitRef.current?.getBoundingClientRect().right ?? window.innerWidth;
    const move = (ev: PointerEvent) => setPanelWidth(clampPanel(right - ev.clientX));
    const stop = () => {
      handle.removeEventListener("pointermove", move);
      handle.removeEventListener("pointerup", stop);
      handle.removeEventListener("pointercancel", stop);
    };
    handle.addEventListener("pointermove", move);
    handle.addEventListener("pointerup", stop);
    handle.addEventListener("pointercancel", stop);
  };

  const attach = (att: Attachment) =>
    setAttachments((list) => (list.some((a) => attachmentKey(a) === attachmentKey(att)) ? list : [...list, att]));

  // A document is never filed into a matter by default: use the conversation's matter, or ask.
  const [matterPrompt, setMatterPrompt] = useState<{ resolve: (m: MatterOption | null) => void } | null>(null);
  const promptRef = useRef<Promise<MatterOption | null> | null>(null);
  const chooseMatter = () => {
    if (!promptRef.current) {
      promptRef.current = new Promise<MatterOption | null>((resolve) =>
        setMatterPrompt({
          resolve: (m) => {
            promptRef.current = null;
            setMatterPrompt(null);
            resolve(m);
          },
        }),
      );
    }
    return promptRef.current;
  };

  /** File an uploaded document in the conversation's matter (asking which one if there is none), index it, and return it as an attachment. */
  const uploadDocument = async (file: File): Promise<Attachment | null> => {
    const problem = isZip(file) ? "Attach one document at a time, not a zip." : fileProblem(file);
    if (problem) {
      toast.error(`${file.name}: ${problem}`);
      return null;
    }
    let matterId = active?.matter_id ?? pendingMatter?.matter_id ?? null;
    let matterCode = pendingMatter?.matter_code ?? "";
    if (!matterId) {
      const chosen = await chooseMatter();
      if (!chosen) return null;
      matterId = chosen.matter_id;
      matterCode = chosen.matter_code;
    }
    setUploading(true);
    try {
      const [outcome] = await uploadToMatter(matterId, [file]);
      if (outcome.status === "failed" || !outcome.documentId) throw new Error(outcome.error || "The document could not be indexed.");
      toast.success(
        outcome.status === "duplicate"
          ? `${file.name} is already in the firm's records and is attached.`
          : `${file.name} is filed${matterCode ? ` to ${matterCode}` : ""} and attached.`,
      );
      return { filename: file.name, document_id: outcome.documentId, content_type: file.type || undefined };
    } catch (err) {
      toast.error(errorText(err, "Upload failed"));
      return null;
    } finally {
      setUploading(false);
    }
  };

  const newConversation = () => {
    if (!isWide) setHistoryOpen(false);
    setPendingMatter(null);
    navigate("/chat");
  };

  const changeScope = async (picked: MatterChoice | null | "auto" | { client: string }) => {
    if (picked && typeof picked === "object" && "client" in picked) {
      setPendingMatter(null);
      setPendingPlan((p) => ({ ...p, scope: { kind: "client", value: picked.client } }));
      appToast(`Searching only ${picked.client}'s matters`);
      return;
    }
    if (picked === null || picked === "auto") {
      // Every matter, or back to the Assistant's choice: sent with the next message, which also clears a matter.
      setPendingMatter(null);
      setPendingPlan((p) => ({ ...p, scope: { kind: picked === null ? "firm" : "auto" } }));
      appToast(picked === null ? "Searching every matter you can access" : "The Assistant will work out where to search");
      return;
    }
    setPendingPlan((p) => ({ ...p, scope: { kind: "matter", value: picked.matter_id } }));
    if (!sessionId) {
      setPendingMatter(picked);
      return;
    }
    try {
      await updateSession(sessionId, { matter_id: picked.matter_id });
      void refreshSessions();
      appToast(`Searching only ${picked.title || picked.matter_number || picked.matter_code}`);
    } catch (err) {
      appToast(err instanceof Error ? err.message : "Could not change the matter");
    }
  };

  // Alt+H (Option+H) shows or hides the history, from anywhere on the page.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!e.altKey || e.metaKey || e.ctrlKey || e.code !== "KeyH") return;
      e.preventDefault();
      setHistoryOpen(!historyOpen);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });
  const historyPane = (onCollapse?: () => void) => (
    <HistoryPane
      sessions={sessionList}
      activeId={sessionId}
      loading={sessions.isPending}
      onNew={newConversation}
      onOpen={(id) => {
        if (!isWide) setHistoryOpen(false);
        navigate(`/chat/${id}`);
      }}
      onRename={async (id, title) => {
        await renameSession(id, title);
        void refreshSessions();
      }}
      onPin={async (id, pinned) => {
        await updateSession(id, { pinned });
        void refreshSessions();
      }}
      onDelete={async (id) => {
        await deleteSession(id);
        void refreshSessions();
        if (id === sessionId) navigate("/chat");
      }}
      onCollapse={onCollapse}
    />
  );

  // What the lawyer added through "+": the matter or client the conversation works in, and the answer style. With
  // none chosen the Assistant works both out from each question (the answer's steps say what it chose).
  const scopeMatterId = scopeChoice && scopeChoice.kind !== "matter" ? null : (sessionId ? active?.matter_id : pendingMatter?.matter_id) ?? null;
  const scopePick = (pick: ScopePick) => {
    if (pick.kind === "firm") void changeScope(null);
    else if (pick.kind === "client") void changeScope({ client: pick.name });
    else void changeScope({ matter_id: pick.matter_id, matter_code: pick.matter_code, matter_number: pick.matter_number, title: pick.title });
  };
  const tabIcon: Record<ContextTab, typeof Briefcase> = { matters: Briefcase, clients: Building2, projects: FolderKanban, library: Library, people: Users, documents: FileText };
  const tabMenuLabel: Record<ContextTab, string> = {
    matters: "Matter…", clients: "Client…", projects: "Documents from a project…", library: "From my library…",
    people: "Documents by a person…", documents: "Firm documents…",
  };
  const tabs = visibleContextTabs(surface);
  const menuTab = (t: ContextTab) => {
    if (!tabs.some((x) => x.id === t)) return null;
    const I = tabIcon[t];
    return (
      <DropdownMenuItem key={t} data-testid={`composer-add-${t}`} onSelect={() => setPickerOpen(true, t)}>
        <I className="mr-2 h-3.5 w-3.5" />
        {tabMenuLabel[t]}
      </DropdownMenuItem>
    );
  };
  const addItems = (
    <>
      {menuTab("documents")}
      {menuTab("library")}
      {menuTab("projects")}
      {menuTab("people")}
      <DropdownMenuSeparator />
      <DropdownMenuLabel className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">Work in</DropdownMenuLabel>
      {menuTab("matters")}
      {menuTab("clients")}
      <DropdownMenuItem data-testid="composer-add-all-matters" onSelect={() => void changeScope(null)}>
        <Globe2 className="mr-2 h-3.5 w-3.5" />
        All matters
      </DropdownMenuItem>
      <DropdownMenuSeparator />
      <DropdownMenuSub>
        <DropdownMenuSubTrigger data-testid="composer-add-skills">
          <Sparkles className="mr-2 h-3.5 w-3.5" />
          Skills
        </DropdownMenuSubTrigger>
        <DropdownMenuSubContent className="max-h-[360px] w-72 overflow-y-auto">
          {skills.isPending && <DropdownMenuLabel className="text-xs font-normal text-muted-foreground">Loading skills…</DropdownMenuLabel>}
          {!skills.isPending && (skills.data ?? []).length === 0 && (
            <DropdownMenuLabel className="text-xs font-normal text-muted-foreground">No skills yet. Add one under Playbooks.</DropdownMenuLabel>
          )}
          {(skills.data ?? []).map((p) => (
            <DropdownMenuItem key={p.playbook_id} data-testid="composer-skill" className="flex items-start gap-2 py-1.5"
              onSelect={() => setChosenPlaybook({ playbook_id: p.playbook_id, version: p.version, title: p.title })}>
              <Check className={cn("mt-0.5 h-3.5 w-3.5 shrink-0", chosenPlaybook?.playbook_id === p.playbook_id ? "text-wine" : "invisible")} />
              <span className="min-w-0">
                <span className="block truncate text-[13px] font-medium text-foreground">{p.title}</span>
                {p.summary && <span className="line-clamp-2 block text-xs text-muted-foreground">{p.summary}</span>}
              </span>
            </DropdownMenuItem>
          ))}
        </DropdownMenuSubContent>
      </DropdownMenuSub>
    </>
  );
  const scopeChip = scopeChoice?.kind === "firm"
    ? <ContextChip icon={Globe2} label="All matters" testId="composer-scope" title="Searching every matter you can access" onRemove={() => void changeScope("auto")} />
    : scopeChoice?.kind === "client" && scopeChoice.value
      ? <ContextChip icon={Building2} label={`Client · ${scopeChoice.value}`} testId="composer-scope" onRemove={() => void changeScope("auto")} />
      : scopeMatterId
        ? <MatterChip matterId={scopeMatterId} pending={sessionId ? null : pendingMatter} onRemove={() => void changeScope("auto")} />
        : null;
  const styleChip = chosenMode
    ? <ContextChip icon={PenLine} label={MODES.find((m) => m.id === chosenMode)?.label ?? chosenMode} testId="composer-style"
        title="How the answer is written" onRemove={() => setPendingPlan((p) => ({ ...p, mode: "auto" }))} />
    : null;
  const contextChips = scopeChip || styleChip ? <>{scopeChip}{styleChip}</> : null;

  const empty = !loadingThread && messages.length === 0;
  const searchItems = (
    <>
      {menuTab("matters")}
      {menuTab("clients")}
      <DropdownMenuItem data-testid="composer-add-all-matters" onSelect={() => void changeScope(null)}>
        <Globe2 className="mr-2 h-3.5 w-3.5" />
        All matters
      </DropdownMenuItem>
    </>
  );
  const modeToggle = canSearch ? <ModeToggle mode={workMode} onChange={changeWorkMode} disabled={streaming} /> : null;
  const composerEl = searching ? (
    <Composer
      hero={empty}
      leading={modeToggle}
      addItems={searchItems}
      context={scopeChip}
      placeholder={empty ? "Ask what the firm knows… (+ to choose a matter or client)" : "Ask a follow-up…"}
      streaming={streaming}
      // Like Ask the Firm, a search still answers from the records when no language model is set up.
      disabled={false}
      uploading={false}
      attachments={[]}
      draft={draft}
      onRemoveAttachment={() => {}}
      onOpenAttachment={() => {}}
      onSend={(t) => void send(t)}
      onStop={turns.stop}
    />
  ) : (
    <Composer
          hero={empty}
          leading={
            <>
              {modeToggle}
              <ForumChip
                chosen={chosenForum}
                plan={shownPlan}
                disabled={streaming}
                onChange={(forum) => setPendingPlan((p) => ({ ...p, forum }))}
              />
              <WebChip
                chosen={chosenWeb}
                plan={shownPlan}
                disabled={streaming}
                onChange={(web) => setPendingPlan((p) => ({ ...p, web }))}
              />
              {modelOptions.length > 1 && !sessionId && (
                <select
                  value={model}
                  onChange={(e) => setModel(e.target.value)}
                  aria-label="Model"
                  className="h-9 cursor-pointer rounded-full border border-border bg-card px-3 text-xs font-medium text-foreground focus:outline-none"
                >
                  {modelOptions.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.label}
                    </option>
                  ))}
                </select>
              )}
            </>
          }
          addItems={addItems}
          context={contextChips}
          streaming={streaming}
          disabled={models.data ? !models.data.configured : false}
          onDraftChange={setTyped}
          playbook={chosenPlaybook}
          onPlaybook={setChosenPlaybook}
          onPrompt={(p) => openPrompt(p.playbook_id)}
          uploading={uploading}
          attachments={attachments}
          draft={draft}
          onRemoveAttachment={(key) => setAttachments((list) => list.filter((a) => attachmentKey(a) !== key))}
          onDropPage={(page) => attach(pageAttachment(page))}
          onOpenAttachment={(a) => openSource({ documentId: a.document_id, title: a.filename, label: "Attached document", quotes: [] })}
          onUpload={(file) => void uploadDocument(file).then((att) => att && attach(att))}
          onPickDocuments={() => setPickerOpen(true)}
          onSend={(t) => void send(t)}
          onStop={turns.stop}
        />
  );

  return (
    <div className="flex h-full min-h-0 bg-background">
      {/* History: docked beside the thread on wide screens, a sheet on small ones. */}
      {isWide && historyOpen && (
        <aside className="w-[272px] shrink-0 border-r border-border" aria-label="Conversation history">
          {historyPane(() => setHistoryOpen(false))}
        </aside>
      )}
      {!isWide && (
        <Sheet open={historyOpen} onOpenChange={setHistoryOpen}>
          <SheetContent side="left" className="w-full max-w-full p-0 sm:max-w-[360px]" aria-describedby={undefined}>
            <SheetTitle className="sr-only">Conversation history</SheetTitle>
            {historyPane()}
          </SheetContent>
        </Sheet>
      )}

      <div className="flex min-h-0 min-w-0 flex-1 flex-col">
      <header className="relative z-20 flex items-center justify-between gap-3 bg-background/80 px-3 py-2 backdrop-blur-xs lg:px-4">
        <div className="flex min-w-0 items-center gap-1.5">
          {!(isWide && historyOpen) && (
            <button
              type="button"
              onClick={() => setHistoryOpen(true)}
              data-testid="chat-history-toggle"
              title={`Show conversation history (${keys("⌥H")})`}
              className="inline-flex h-8 shrink-0 items-center gap-1.5 rounded-md border border-border bg-card px-2.5 text-xs font-medium text-foreground hover:bg-secondary"
            >
              <History className="h-4 w-4 text-muted-foreground" />
              <span className="hidden sm:inline">History</span>
            </button>
          )}
          {sessionId && <button
            type="button"
            onClick={newConversation}
            data-testid="chat-new"
            title="New conversation"
            aria-label="New conversation"
            className="inline-flex h-8 shrink-0 items-center gap-1.5 rounded-md px-2 text-xs font-medium text-muted-foreground hover:bg-secondary hover:text-foreground"
          >
            <Plus className="h-4 w-4" />
            <span className="hidden md:inline">New</span>
          </button>}
          <h1 className="ml-1 truncate font-display text-base font-normal text-ink" data-testid="chat-title">
            {active?.title?.trim() || (sessionId ? "Untitled conversation" : "New conversation")}
          </h1>
        </div>

        <div className="flex shrink-0 items-center gap-2">
          {sessionId && messages.length > 0 && surface.assistant && (
            <button type="button" data-testid="chat-save-prompt"
              title="Turn this conversation into a reusable prompt, skill or workflow"
              onClick={() => navigate(`/skills?create=1&session=${encodeURIComponent(sessionId)}`)}
              className="flex items-center gap-1.5 rounded-md border border-border bg-card px-2 py-1 text-xs font-medium hover:bg-secondary">
              <Icon name="bookmark_add" style={{ fontSize: 16 }} />
              <span className="hidden md:inline">Save as prompt</span>
            </button>
          )}
          {sessionId && messages.length > 0 && (
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <button
                  type="button"
                  title="Download this conversation"
                  aria-label="Download this conversation"
                  data-testid="chat-export"
                  className="flex items-center gap-1.5 rounded-md border border-border bg-card px-2 py-1 text-xs font-medium hover:bg-secondary"
                >
                  <Icon name="download" style={{ fontSize: 16 }} />
                  <span className="hidden md:inline">Download</span>
                </button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="w-48">
                <DropdownMenuItem
                  data-testid="chat-export-docx"
                  onSelect={() =>
                    void downloadFile(`/api/chat/sessions/${encodeURIComponent(sessionId)}/export.docx`, "conversation.docx").catch((err) =>
                      appToast(err instanceof Error ? err.message : "The download failed"),
                    )
                  }
                >
                  Word document (.docx)
                </DropdownMenuItem>
                <DropdownMenuItem
                  data-testid="chat-export-md"
                  onSelect={() => {
                    const title = active?.title?.trim() || "Conversation";
                    downloadText(safeFilename(title), conversationAsMarkdown(title, messages));
                  }}
                >
                  Markdown (.md)
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          )}
          {/* Nothing cited yet, nothing to show: the switch appears with the first source. */}
          {(threadDocs.length > 0 || rightTab === "sources") && <button
            type="button"
            onClick={() => setRightTab(rightTab === "sources" ? null : "sources")}
            aria-pressed={rightTab === "sources"}
            data-testid="chat-sources-toggle"
            title={`${threadDocs.length} ${threadDocs.length === 1 ? "document" : "documents"} cited in this conversation`}
            className={cn(
              "flex items-center gap-1.5 rounded-md border px-2 py-1 text-xs font-medium transition-colors",
              rightTab === "sources" ? "border-wine/40 bg-wine-soft text-wine" : "border-border bg-card hover:bg-secondary",
            )}
          >
            <FileText className="h-3.5 w-3.5 text-muted-foreground" />
            <span>Sources</span>
            <span className="rounded bg-wine-soft px-1.5 py-0.5 font-mono text-xs font-semibold text-wine">
              {threadDocs.length}
            </span>
          </button>}
        </div>
      </header>

      <div ref={splitRef} className="relative flex min-h-0 flex-1 overflow-hidden">
      <section className="relative flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">

        {/* Chat Thread Messages Area */}
        <div ref={scroll.ref} onScroll={scroll.onScroll} className="flex-1 overflow-y-auto px-4 py-5 lg:px-6" data-testid="chat-thread">
          <div className={cn("mx-auto max-w-3xl", empty ? "flex min-h-full flex-col justify-center" : "space-y-7")}>
            {loadingThread && (
              <div className="flex items-center gap-2 text-sm text-muted-foreground py-10 justify-center">
                <Sparkles className="w-4 h-4 animate-spin text-primary" />
                <span>Loading conversation…</span>
              </div>
            )}

            {empty && (
              <EmptyThread
                composer={composerEl}
                search={searching ? { ideas, onAsk: (q) => void send(q) } : undefined}
                suggestions={suggestions.data ?? []}
                matterId={active?.matter_id ?? pendingMatter?.matter_id}
                onPick={(s) => void send(s)}
                onInsert={(text, file) => {
                  if (file) attach(file);
                  setDraft({ text, nonce: Date.now() });
                }}
                onQuickAction={(q) => {
                  setChosenPlaybook({ playbook_id: q.playbook_id, version: q.version, title: q.title });
                  setDraft({ text: q.prompt, nonce: Date.now() });
                  if (q.needs_documents) setPickerOpen(true);
                }}
              />
            )}

            <ThreadMessages
              messages={messages}
              setMessages={setMessages}
              sessionId={sessionId}
              streaming={streaming}
              onSend={(text, files, choose, mode) => void send(text, files, choose, mode)}
              onContinue={(id, answers, text, files) => void continueAnswer(id, answers, text, files)}
              onUpload={uploadDocument}
              onOpenCitation={openCitation}
              onOpenSource={openSource}
            />
          </div>
        </div>

        <JumpToLatest show={scroll.showJump} onJump={scroll.jump} />

        {!empty && composerEl}

      </section>

      {rightTab && (
        <>
          <div
            role="separator"
            aria-orientation="vertical"
            aria-label="Resize document panel"
            tabIndex={0}
            onPointerDown={startResize}
            onKeyDown={(e) => {
              if (e.key === "ArrowLeft") setPanelWidth((w) => clampPanel(w + 32));
              if (e.key === "ArrowRight") setPanelWidth((w) => clampPanel(w - 32));
            }}
            data-testid="split-handle"
            className="group relative hidden w-1.5 shrink-0 cursor-col-resize bg-border/70 transition-colors hover:bg-wine/40 focus-visible:bg-wine/50 focus-visible:outline-none lg:block"
          >
            <span className="absolute left-1/2 top-1/2 h-8 w-0.5 -translate-x-1/2 -translate-y-1/2 rounded bg-muted-foreground/40 group-hover:bg-wine" />
          </div>
          <div
            className="absolute inset-0 z-40 flex min-h-0 flex-col bg-card lg:static lg:z-auto lg:w-[var(--panel-w)] lg:shrink-0"
            style={{ ["--panel-w" as string]: `${panelWidth}px` }}
            data-testid="chat-right-panel"
          >
            <div className="flex items-center gap-1 border-b border-border px-2 py-1.5" role="tablist" aria-label="Evidence">
              {([
                ["document", "Document"],
                ["sources", `All sources · ${threadDocs.length}`],
              ] as const).map(([id, label]) => (
                <button
                  key={id}
                  type="button"
                  role="tab"
                  aria-selected={rightTab === id}
                  disabled={id === "document" && !source}
                  onClick={() => setRightTab(id)}
                  data-testid={`chat-panel-tab-${id}`}
                  className={cn(
                    "rounded-md px-2.5 py-1 text-xs disabled:opacity-40",
                    rightTab === id ? "bg-secondary font-semibold text-ink" : "text-muted-foreground hover:text-foreground",
                  )}
                >
                  {label}
                </button>
              ))}
              <button
                type="button"
                onClick={() => setRightTab(null)}
                aria-label="Close panel"
                title="Close panel"
                data-testid="chat-panel-close"
                className="ml-auto rounded p-1 text-muted-foreground hover:bg-secondary hover:text-foreground"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="min-h-0 flex-1">
              {rightTab === "document" && source ? (
                <CitationDocumentPanel source={source} />
              ) : (
                <ThreadSources docs={threadDocs} onOpen={(c) => openCitation(c)} />
              )}
            </div>
          </div>
        </>
      )}
      </div>
      </div>

      {matterPrompt && <MatterForUpload onChoose={matterPrompt.resolve} />}
      <RunPromptDialog prompt={runPrompt} open={!!runPrompt} onOpenChange={(o) => !o && setRunPrompt(null)} surface="slash"
        onFilled={(text, docs) => {
          docs.forEach((d) => attach({ document_id: d.document_id, filename: d.title }));
          setDraft({ text, nonce: Date.now() });
        }} />

      <ContextPicker
        open={pickerOpen}
        tab={contextTab}
        onTabChange={setContextTab}
        onOpenChange={(open) => setPickerOpen(open, contextTab)}
        attached={attachments.map((a) => a.document_id)}
        only={searching ? ["matters", "clients"] : undefined}
        onAttach={(doc) => attach({ document_id: doc.document_id, filename: doc.title })}
        onScope={scopePick}
      />
    </div>
  );
}

/** The matter the conversation works in, by its number (the title on hover). */
function MatterChip({ matterId, pending, onRemove }: { matterId: string; pending: MatterChoice | null; onRemove: () => void }) {
  const saved = useMatter(pending ? "" : matterId);
  const m = pending ?? (saved.data ? { matter_code: saved.data.matter.matter_code, matter_number: saved.data.matter.matter_number, title: saved.data.matter.title } : null);
  const label = m ? `${m.matter_number || m.matter_code} · ${m.title}` : "Matter";
  return <ContextChip icon={Briefcase} label={label} title={`Searching only ${m?.title ?? "this matter"}`} testId="composer-scope" onRemove={onRemove} />;
}
