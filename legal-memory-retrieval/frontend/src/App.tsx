import { useSurface, useSurfaceReady } from "@/api/surface";
import { lazy, Suspense } from "react";
import { Routes, Route, Navigate, useLocation, useParams } from "react-router-dom";
import { AppShell } from "@/components/shell/AppShell";
import { TodayPage } from "@/pages/TodayPage";
import { TableSkeleton } from "@/components/common/primitives";
import { ErrorBoundary } from "@/components/common/ErrorBoundary";

// Each page loads when first opened, so the first screen does not carry the editor, chat or admin code.
const AdminPage = lazy(() => import("@/pages/AdminPage").then((m) => ({ default: m.AdminPage })));
const SearchPage = lazy(() => import("@/pages/SearchPage").then((m) => ({ default: m.SearchPage })));
const DocumentEditorPage = lazy(() => import("@/pages/DocumentEditorPage").then((m) => ({ default: m.DocumentEditorPage })));
const AskPage = lazy(() => import("@/pages/AskPage").then((m) => ({ default: m.AskPage })));
const ChatPage = lazy(() => import("@/pages/ChatPage").then((m) => ({ default: m.ChatPage })));
const MattersPage = lazy(() => import("@/pages/MattersPage").then((m) => ({ default: m.MattersPage })));
const MatterDetailPage = lazy(() => import("@/pages/MatterDetailPage").then((m) => ({ default: m.MatterDetailPage })));
const DocumentsPage = lazy(() => import("@/pages/DocumentsPage").then((m) => ({ default: m.DocumentsPage })));
const DocumentDetailPage = lazy(() => import("@/pages/DocumentDetailPage").then((m) => ({ default: m.DocumentDetailPage })));
const DocumentHistoryRedirect = lazy(() => import("@/pages/DocumentDetailPage").then((m) => ({ default: m.DocumentHistoryRedirect })));
const ClientsPage = lazy(() => import("@/pages/ClientsPage").then((m) => ({ default: m.ClientsPage })));
const ClientDetailPage = lazy(() => import("@/pages/ClientDetailPage").then((m) => ({ default: m.ClientDetailPage })));
const PeoplePage = lazy(() => import("@/pages/PeoplePage").then((m) => ({ default: m.PeoplePage })));
const PersonDetailPage = lazy(() => import("@/pages/PersonDetailPage").then((m) => ({ default: m.PersonDetailPage })));
const CalendarPage = lazy(() => import("@/pages/CalendarPage").then((m) => ({ default: m.CalendarPage })));
const ArgumentsPage = lazy(() => import("@/pages/ArgumentsPage").then((m) => ({ default: m.ArgumentsPage })));
const FullEditorPage = lazy(() => import("@/pages/FullEditorPage").then((m) => ({ default: m.FullEditorPage })));
const ProjectsPage = lazy(() => import("@/pages/ProjectsPage").then((m) => ({ default: m.ProjectsPage })));
const ProjectPage = lazy(() => import("@/pages/ProjectPage").then((m) => ({ default: m.ProjectPage })));
const LibraryPage = lazy(() => import("@/pages/LibraryPage").then((m) => ({ default: m.LibraryPage })));
const SkillsLibraryPage = lazy(() => import("@/pages/SkillsLibraryPage").then((m) => ({ default: m.SkillsLibraryPage })));
const TemplatesPage = lazy(() => import("@/pages/TemplatesPage").then((m) => ({ default: m.TemplatesPage })));
const NotFoundPage = lazy(() => import("@/pages/NotFoundPage").then((m) => ({ default: m.NotFoundPage })));
const WorkbenchPage = lazy(() => import("@/pages/WorkbenchPage").then((m) => ({ default: m.WorkbenchPage })));
const OpsHomePage = lazy(() => import("@/pages/OpsHomePage").then((m) => ({ default: m.OpsHomePage })));
const NewMatterPage = lazy(() => import("@/pages/NewMatterPage").then((m) => ({ default: m.NewMatterPage })));
const TimePage = lazy(() => import("@/pages/TimePage").then((m) => ({ default: m.TimePage })));
const BillingPage = lazy(() => import("@/pages/BillingPage").then((m) => ({ default: m.BillingPage })));
const InboxPage = lazy(() => import("@/pages/InboxPage").then((m) => ({ default: m.InboxPage })));
const IntakePage = lazy(() => import("@/pages/IntakePage").then((m) => ({ default: m.IntakePage })));
const InvoicePage = lazy(() => import("@/pages/InvoicePage").then((m) => ({ default: m.InvoicePage })));
const SettingsPage = lazy(() => import("@/pages/SettingsPage").then((m) => ({ default: m.SettingsPage })));

function ToDocument() {
  const { id = "" } = useParams();
  return <Navigate to={`/documents/${encodeURIComponent(id)}`} replace />;
}

function PaymentsRedirect() {
  const { search } = useLocation();
  const q = new URLSearchParams(search);
  q.set("tab", "payments");
  return <Navigate to={`/billing?${q}`} replace />;
}

function App() {
  const { pathname } = useLocation();
  const surface = useSurface();
  const surfaceReady = useSurfaceReady();
  return (
    <AppShell>
      <ErrorBoundary what="This page" resetKey={pathname}>
      <Suspense fallback={<div className="w-full px-6 py-8"><TableSkeleton /></div>}>
      {!surfaceReady ? (
        <div className="w-full px-6 py-8"><TableSkeleton /></div>
      ) : (
      <Routes>
        <Route path="/" element={<TodayPage />} />
        {/* The Inbox (sidebar, bell, /updates) is for everyone; its practice notices show only with MatterOps on. */}
        <Route path="/inbox" element={<InboxPage />} />
        {surface.matter_ops && <>
          <Route path="/home" element={<OpsHomePage />} />
          <Route path="/ops" element={<Navigate to="/" replace />} />
          <Route path="/ops/new" element={<NewMatterPage />} />
          <Route path="/ops/intake" element={<IntakePage />} />
          <Route path="/payments" element={<PaymentsRedirect />} />
          {surface.ops_ai && <Route path="/ops/intake/:id" element={<NewMatterPage />} />}
          <Route path="/time" element={<TimePage />} />
          <Route path="/billing" element={<BillingPage />} />
          <Route path="/billing/invoices" element={<Navigate to="/billing" replace />} />
          <Route path="/billing/invoices/:id" element={<InvoicePage />} />
        </>}
        {surface.ask && <Route path="/ask/:answerId?" element={<AskPage />} />}
        {/* One route so opening a new conversation's URL mid-answer doesn't remount the page. */}
        {surface.assistant && <Route path="/chat/:sessionId?" element={<ChatPage />} />}
        {surface.assistant && <Route path="/assistant" element={<Navigate to="/chat" replace />} />}
        {surface.assistant && <Route path="/skills" element={<SkillsLibraryPage />} />}
        <Route path="/matters" element={<MattersPage />} />
        <Route path="/matters/:id" element={<MatterDetailPage />} />
        {surface.projects && <Route path="/projects" element={<ProjectsPage />} />}
        {surface.projects && <Route path="/projects/:id" element={<ProjectPage />} />}
        <Route path="/work/:kind/:id" element={<WorkbenchPage />} />
        {surface.projects && <Route path="/library" element={<LibraryPage />} />}
        {surface.projects && <Route path="/templates" element={<TemplatesPage />} />}
        <Route path="/documents" element={<DocumentsPage />} />
        <Route path="/documents/:id" element={<DocumentDetailPage />} />
        <Route path="/documents/:id/history" element={<DocumentHistoryRedirect />} />
        {/* In-browser editing is off in the MVP build: old links land on the document itself. */}
        <Route path="/documents/:id/edit" element={surface.word_editor ? <DocumentEditorPage /> : <ToDocument />} />
        <Route path="/documents/:id/write" element={surface.word_editor ? <FullEditorPage /> : <ToDocument />} />
        <Route path="/clients" element={<ClientsPage />} />
        <Route path="/clients/:id" element={<ClientDetailPage />} />
        <Route path="/people" element={<PeoplePage />} />
        <Route path="/people/:id" element={<PersonDetailPage />} />
        <Route path="/calendar" element={<CalendarPage />} />
        <Route path="/deadlines" element={<Navigate to="/calendar" replace />} />
        {surface.knowledge && <Route path="/arguments" element={<ArgumentsPage />} />}
        <Route path="/teams" element={<Navigate to="/settings#teams" replace />} />
        <Route path="/updates" element={<Navigate to="/inbox?tab=updates" replace />} />
        {surface.agent_protocol && <Route path="/approvals" element={<Navigate to="/inbox?tab=proposals" replace />} />}
        <Route path="/search" element={<SearchPage />} />
        <Route path="/settings" element={<SettingsPage />} />
        <Route path="/admin" element={<AdminPage />} />
        {/* The sign-in page itself shows whenever nobody is signed in; once signed in, /login means home. */}
        <Route path="/login" element={<Navigate to="/" replace />} />
        {/* Old links to a screen this build switches off land on Home; any other unknown address says so. */}
        {[
          ...(surface.ask ? [] : ["/ask/*"]),
          ...(surface.assistant ? [] : ["/chat/*", "/assistant"]),
          ...(surface.projects ? [] : ["/projects/*", "/library", "/templates"]),
          ...(surface.knowledge ? [] : ["/arguments"]),
        ].map((path) => <Route key={path} path={path} element={<Navigate to="/" replace />} />)}
        <Route path="*" element={<NotFoundPage />} />
      </Routes>
      )}
      </Suspense>
      </ErrorBoundary>
    </AppShell>
  );
}

export default App;
