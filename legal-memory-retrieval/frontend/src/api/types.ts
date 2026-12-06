import type { ChatEventType } from './chatEvents'
// Response types mirror the FastAPI payloads (see app/api/routers/*).
// Keep them in sync with tests/test_ui_contract.py.

export type Paged<T> = {
  total: number; items: T[]
  /** How the search box was read: the filters found in it, and anything that could not be used. */
  search?: {
    text: string; filters: { operator: string; value: string; negated: boolean }[]; problems: string[]
    /** Present when plain words were read as filters: what was written, how each part was read, and why. */
    interpreted?: { original: string; query: string; residual: string; used_llm: boolean; applied: { operator: string; value: string; phrase: string; because: string }[] }
  }
}

export type Matter = {
  matter_id: string
  /** The viewer follows it (matter page only). */
  following?: boolean
  /** Retention, legal holds and disposal (matter page only). */
  record?: import('./records').MatterRecord | null
  matter_code: string
  /** The number the firm quotes: client number + the matter's running number (plan 21 S4). */
  matter_number?: string | null
  title: string
  client_id: string
  client_name: string | null
  practice_area: string
  matter_type: string
  status: string | null
  jurisdiction: string | null
  opened_date: string | null
  closed_date: string | null
  outcome: string | null
  restricted: boolean
  /** List view only. */
  lead_name?: string | null
  lead_member_id?: string | null
  next_deadline_date?: string | null
  next_deadline_title?: string | null
  document_count?: number
}

export type TeamMember = {
  member_id: string
  name: string
  role: string
  role_on_matter: string
  office: string | null
  started_at?: string | null
  ended_at?: string | null
  /** False once the assignment has ended (no longer counts as the team). */
  active?: boolean
  /** What this person may do on the matter, as the server applies it (plan 29 W4). */
  access?: 'read' | 'edit' | 'manage'
}

export type MatterDetail = {
  matter: Matter & {
    opposing_party: string | null
    court: string | null
    office: string | null
    legal_issues: string[]
    facts: string[]
    classification: string
    claim_amount?: number | null
    row_version?: number
    client_number?: string | null
    /** The conflict check on record and Risk's decision on it (null = waiting). */
    conflict_check_id?: string | null
    conflict_decision?: 'clear' | 'conflict' | 'waived' | null
    archived_at?: string | null
    /** Why documents cannot be filed here right now (pending, closed read-only), or null. */
    filing_block?: string | null
    /** Who can open it: everyone in the firm, the matter's team, or named people only. */
    access_mode?: 'open' | 'team' | 'restricted'
    profile?: Record<string, unknown>
  }
  team: TeamMember[]
  documents: DocumentItem[]
  /** Profile fields grouped under their headings (plan 21 S5). */
  profile_sections?: import('./profileFields').ProfileSection[]
  /** What the viewer may do on this matter. */
  my_level?: 'none' | 'read' | 'edit' | 'manage'
  /** The same, spelled out: lifecycle (close, reopen, archive) stays true on a read-only matter for its managers. */
  abilities?: { level: string; edit: boolean; manage: boolean; lifecycle: boolean; read_only: boolean; delete: boolean }
}

export type TimelineEvent = {
  date: string | null
  author: string | null
  event: string
  doc_id: string | null
  doc_type: string
  /** "document" (a document's date) or "entry" (entered by someone; editable). */
  source?: 'document' | 'entry'
  detail?: string
  event_id?: string
  row_version?: number
}

export type MatterArgument = {
  argument_id: string
  issue: string
  position: string | null
  argument: string
  outcome: string | null
  row_version?: number
}

export type RelatedMatter = Pick<
  Matter,
  'matter_id' | 'matter_code' | 'matter_number' | 'title' | 'client_name' | 'practice_area' | 'status' | 'outcome' | 'restricted'
> & { relation?: string; note?: string; manual?: boolean }

export type DocumentItem = {
  document_id: string
  /** The permanent number lawyers quote (plan 21 S3). */
  doc_number?: number
  matter_id?: string
  matter_code?: string
  title: string
  document_type: string
  author_name: string | null
  origin?: 'firm' | 'received' | 'public' | null
  doc_date: string | null
  status: string | null
  version: string | null
  /** List view only. */
  mime_type?: string | null
  /** Document privacy; null/absent = follows the matter. */
  privacy?: 'private' | 'restricted' | null
  /** Who has it checked out (list view), if anyone. */
  checked_out_by?: string | null
  checked_out_by_name?: string | null
  checkout_overdue?: boolean | null
  /** The viewer starred it. */
  is_favourite?: boolean
  matter_title?: string | null
  /** Where it lives (list view with homes=all). */
  home_kind?: 'matter' | 'project' | 'library' | 'firm'
  home_id?: string | null
  home_label?: string | null
  /** Someone else's library file nobody shared with the viewer: seen only through Risk & compliance. */
  oversight?: boolean
  folder_path?: string
  matter_number?: string | null
  /** Profile field values ({field_key: value}). */
  profile?: Record<string, unknown>
}

export type DocumentDetail = DocumentItem & {
  /** Profile fields grouped under their headings (plan 21 S7). */
  profile_sections?: import('./profileFields').ProfileSection[]
  /** Number with the open version, e.g. "85423.4". */
  display_number?: string | null
  client_id: string | null
  body: string | null
  highlighted_body: string | null
  match_count: number
  chunks: { chunk_id: string; chunk_index: number; text: string }[]
  highlight_chunk_id: string | null
  matter_info: { title: string; client_name: string | null; court: string | null; practice_area: string } | null
  current_version_id?: string | null
  chunk_count?: number
  block_count?: number
  page_count?: number | null
  has_original?: boolean
  /** False in a view-only matter for someone who can only read it. */
  can_download?: boolean
  /** The viewer follows it (its changes show under Updates). */
  following?: boolean
  /** How many live links let someone outside the firm open it. */
  shared_outside?: number
  /** Whether it is a declared record, whether its matter is under a legal hold, and what the viewer may do about it. */
  record?: import('./records').DocumentRecord | null
  current_version?: {
    version_id: string
    version_number?: number
    version_status?: string
    version_label?: string
    author_name?: string
    created_at?: string
    change_summary?: string
    page_count?: number | null
  }
}

export type DocVersion = {
  version_id: string
  version_number?: number
  version_label?: string
  version_status?: string
  author_name?: string
  created_at?: string
  body?: string
  change_summary?: string
  page_count?: number | null
  parent_version_id?: string | null
  content_sha256?: string
  source?: string
}

export type DocumentOutlineItem = {
  block_id: string
  section_id: string | null
  section_title: string
  page_number: number
  sequence: number | null
  index: number
  outline_source: 'native' | 'generated'
}

export type DocumentChunk = {
  chunk_id: string
  chunk_index: number
  text: string
}

export type DocumentBlock = {
  block_id: string
  page_number?: number
  sequence?: number
  section_id?: string | null
  section_title?: string | null
  block_type?: string
  text: string
  start_offset?: number
  end_offset?: number
}

export type ClientItem = {
  client_id: string
  client_number?: string | null
  name: string
  industry: string | null
  size: string | null
  headquarters: string | null
  /** Intake: prospective until the conflict check is cleared. */
  status?: 'prospective' | 'active' | 'on_hold' | 'inactive' | 'declined'
  /** Counted over the matters the caller can see. */
  open_matters?: number
  total_matters?: number
  relationship_lead?: string | null
  relationship_lead_id?: string | null
}

export type ClientNote = {
  note_id: string
  kind: 'prefers' | 'avoid' | 'terms'
  text: string
  source_matter_id: string | null
  source_matter_code: string | null
  source_matter_number?: string | null
  author_name: string | null
}

export type ClientDetail = ClientItem & import('@/components/clients/ClientExtras').ClientExtrasData & {
  profile_sections?: import('./profileFields').ProfileSection[]
  locations: string[]
  aliases: string[]
  matters: Pick<Matter, 'matter_id' | 'matter_code' | 'matter_number' | 'title' | 'practice_area' | 'status' | 'opened_date'>[]
  notes: ClientNote[]
}

export type Person = {
  member_id: string
  name: string
  role: string
  /** False for someone who has left or is away (only administrators see them). */
  active?: boolean
  email?: string | null
  practice_areas: string[]
  specializations: string[]
  office: string | null
  joined_year: number | null
  is_lawyer: boolean
  /** Open matters the person is on (that the caller can see). List view only. */
  current_matters?: number
}

export type PersonDetail = {
  person: Person
  matters: (Pick<Matter, 'matter_id' | 'matter_code' | 'matter_number' | 'title' | 'status' | 'practice_area'> & {
    role_on_matter: string
  })[]
}

export type Deadline = {
  id: string
  title: string
  kind: 'hearing' | 'filing' | 'limitation' | 'compliance'
  due: string
  status: 'open' | 'done'
  notes: string | null
  court: string | null
  matter_id: string
  matter_code: string
  matter_title: string
  client_name: string | null
  owner_member_id: string | null
  owner_name: string | null
}

/** disputes: argued in a dispute or petition; pcij: PCIJ docket entry; unsc: Security Council record. */
export type ArgumentKind = 'disputes' | 'pcij' | 'unsc'

export type ArgumentItem = MatterArgument & {
  matter_number?: string | null
  matter_id: string
  matter_code: string
  matter_title: string
  practice_area: string
  kind?: ArgumentKind
  court?: string | null
  matter_type?: string | null
  opened_date?: string | null
  matter_status?: string | null
  lead_name?: string | null
  lead_member_id?: string | null
  supporting_documents?: { document_id: string; title: string; document_type: string | null }[]
}

export type Team = { name: string; lawyers: number; active_matters: number }

export type HomeStats = {
  firm: string
  counts: {
    matters: number
    documents: number
    arguments: number
    clients: number
    open_deadlines: number
    people: number
  }
}

export type SearchResult = {
  kind: 'matter' | 'document' | 'client' | 'member'
  id: string
  code: string
  title: string
  subtitle: string | null
  meta: string | null
  status: string | null
  /** Documents only: whether the title/type or the document's text matched. */
  match_kind?: 'title' | 'content' | 'number'
  /** Documents only: a matching passage with the hit words wrapped in << >>. */
  snippet?: string | null
}

/** The firm's own words for Client and Matter (firm settings, captions.*). */
export type Captions = { client: string; clients: string; matter: string; matters: string }

export type FirmProfile = {
  name: string
  descriptor: string | null
  office: string | null
  captions?: Captions
}

export type SystemInfo = {
  auth_enabled: boolean
  retrieval_engine: string
  index_version: string
  embedding_version: string
  knowledge_version: number
  features: Record<string, boolean>
  /** Product surface switches (plan 21). */
  surface?: Record<string, boolean>
}

export type ChatSession = {
  id: string
  title: string | null
  matter_id: string | null
  model: string | null
  member_id: string | null
  pinned?: boolean
  /** Choices the lawyer made on the composer chips; they stay until set back to Auto (plan 38). */
  plan_choices?: PlanChoices
  /** Listing only. */
  matter_code?: string | null
  first_question?: string | null
  status: string
  created_at: string
  updated_at: string
}

export type PlanConfidence = 'high' | 'medium' | 'low'
export type PlanMode = 'cite' | 'reason' | 'research' | 'review'
export type PlanForum = 'international' | 'india' | 'us' | 'none'
export type PlanScopeKind = 'matter' | 'client' | 'firm' | 'attachments'

/** What the Assistant decided a turn is about (app/chat/turn_plan.py): the first event of every answer. */
export type TurnPlan = {
  scope: {
    kind: PlanScopeKind | 'workspace'
    matter_ids: string[]
    label: string
    confidence: PlanConfidence
    why: string
    source: string
    matters: { matter_id: string; matter_code?: string | null; matter_number?: string | null; title?: string | null; client_name?: string | null }[]
    client?: string | null
    note?: string | null
  }
  mode: { value: PlanMode; confidence: PlanConfidence; why: string; source: string }
  forum: { legal_system: string | null; court: string | null; label: string; confidence: PlanConfidence; why: string; source: string }
  deliverable: { value: 'answer' | 'memo' | 'table' | 'edits' | 'document' | 'presentation'; confidence: PlanConfidence; why: string; source: string }
  sources: { firm: boolean; authorities: boolean; attachments: boolean; web: 'off' | 'suggest' | 'on'; web_why?: string }
  ask: { question: string; options: { kind: 'matter' | 'firm'; value: string; label: string; detail: string }[] } | null
}

/** Chips the lawyer set. "auto" (sent once) hands the decision back to the Assistant. */
export type PlanChoices = {
  scope?: { kind: PlanScopeKind | 'auto'; value?: string | null }
  mode?: PlanMode | 'auto'
  forum?: PlanForum | 'auto'
  web?: 'on' | 'off' | 'auto'
}

/** One verified quote: exact text and its character offsets in the source document. */
export type CitationQuote = {
  quote?: string
  page?: number | string | null
  verification?: { verified?: boolean; start_char?: number; end_char?: number }
}

export type Citation = {
  ref?: number
  document_id?: string
  chunk_id?: string
  title?: string
  snippet?: string
  matter_id?: string
  quote?: string
  quotes?: CitationQuote[]
  /** Whether the cited text supports the whole statement (supported) or only part of it. */
  support?: 'supported' | 'partial'
  verified?: boolean
  /** The version the quote was read from: the citation opens that version, even after newer ones (plan 38). */
  version_id?: string | null
  version_number?: number | null
  [key: string]: unknown
}

/** What the grounding check did to an answer before it was shown. */
export type GroundingReport = {
  checked: number
  supported: number
  partial: number
  contradicted?: number
  /** Statements the sources do not support (removed). Statements the checker never ruled on are `unverified`. */
  removed: number
  /** Statements the checker gave no verdict on: not shown, but not found unsupported either. */
  unverified?: number
  /** Part of the answer was checked and part was not; asking again checks the rest. */
  incomplete?: boolean
  removed_statements?: { text: string; verdict: string; reason?: string }[]
}

/** One Assistant event, streamed or saved with an answer. Types are declared in app/chat/events.py. */
export type ChatEvent = { type: ChatEventType; [key: string]: unknown }

/** A document attached to a user message. */
/** The page (or part) of the document the lawyer pointed at, addressed as the viewer shows it. */
export type PageReference = { unit: "page" | "part"; number: number; version_id?: string; part_size?: number; rendered?: boolean }

export type Attachment = { filename: string; document_id: string; content_type?: string; reference?: PageReference }

/** One suggested change to a document, reviewed on a card in the chat. */
export type EditProposal = {
  id: string
  original: string
  proposed: string
  reason: string
  page: number | null
  located: boolean
  status: 'pending' | 'accepted' | 'rejected'
  /** Set once accepting wrote the edit into the document: the version it went into. */
  applied_version_id?: string
  applied_version_number?: number
  applied_from_version_id?: string
  /** Why the last attempt to write it into the document failed. */
  apply_error?: string
}

/** Question the assistant needs answered before it continues. */
export type AskInputItem = {
  id: string
  kind: 'choice' | 'text' | 'documents'
  question?: string
  options?: { value: string }[]
}

export type ChatMessage = {
  id?: string
  session_id?: string
  role: 'user' | 'assistant' | 'system'
  content: string
  /** The answer paused on questions and can continue where it stopped once they are answered (plan 38). */
  resumable?: boolean
  events?: ChatEvent[] | null
  citations?: Citation[] | null
  files?: Attachment[] | null
  created_at?: string
}

export type ChatModel = { id: string; label: string; provider: string; default: boolean }

/** A matter record returned with an Ask the Firm answer (app/km/answer.py `_card_summary`). */
export type MatterCard = {
  matter_id: string
  matter_code: string
  matter_number?: string | null
  title: string
  client_name?: string | null
  opposing_party?: string | null
  practice_area?: string | null
  matter_type?: string | null
  status?: string | null
  court?: string | null
  jurisdiction?: string | null
  office?: string | null
  opened_date?: string | null
  closed_date?: string | null
  claim_amount?: string | null
  outcome?: string | null
  facts?: string[]
  legal_issues?: string[]
  team?: { member_id: string; name: string; role?: string | null; office?: string | null; role_on_matter?: string | null }[]
  document_count?: number
  documents?: { document_id: string; title: string; document_type?: string | null; doc_date?: string | null; author_name?: string | null; status?: string | null }[]
  deadlines?: { title: string; kind?: string | null; due_date: string; court?: string | null; status?: string | null }[]
}

/** Matters, documents and people behind an Ask the Firm answer (app/km/panel.py). Every row says why. */
export type KmPanel = {
  matters: {
    matter_id: string
    matter_code: string
    matter_number?: string | null
    title: string
    client_name?: string | null
    practice_area?: string | null
    status?: string | null
    lead?: string | null
    document_count?: number
    /** asked | evidence | similar | related */
    relation: string
    why: string
  }[]
  documents: {
    document_id: string
    doc_number?: number | null
    title?: string | null
    document_type?: string | null
    doc_date?: string | null
    author_name?: string | null
    matter_id?: string | null
    matter_code?: string | null
    page_number?: number | null
    snippet?: string
    why: string
    cited: boolean
  }[]
  people: {
    member_id: string
    name: string
    role?: string | null
    office?: string | null
    on_matters: { matter_id: string; matter_code: string; role_on_matter?: string | null }[]
    why: string
  }[]
}

/** One question from the member's Ask the Firm history. */
export type AskHistoryItem = { id: string; query: string; scope: string | null; scope_type: string | null; asked_at: string }

/** Documents containing the words asked about: matches, not support for any statement. */
export type TextMatches = {
  total: number
  /** How many carry the words as written. */
  as_written: number
  documents: {
    document_id: string
    title?: string | null
    matter_id: string
    matter_label?: string | null
    matter_title?: string | null
    page_number?: number | null
    snippet?: string | null
    as_written: boolean
  }[]
}

export type AskResult = {
  text_matches?: TextMatches | null
  /** Set when the question was not in English. ``translated`` false: the answer is shown in English. */
  language?: { code: string; name: string; rtl: boolean; translated: boolean } | null
  /** The checked English answer behind a translated one. */
  english?: { question: string; answer: string; key_finding: string } | null
  /** Set when this answer follows up on an earlier one. */
  follow_up_of?: string | null
  follow_up_query?: string | null
  answer?: string
  key_finding?: string
  abstained?: boolean
  reason?: string
  /** answered | not_found | insufficient | fallback */
  status?: string
  people?: Array<Record<string, unknown>>
  matter_cards?: MatterCard[]
  panel?: KmPanel | null
  resolved_scope?: { kind?: string; label?: string; method?: string; matter_ids?: string[] } | null
  structured_citations?: Array<Record<string, unknown>>
  sources?: Array<Record<string, unknown>>
  /** [n] markers in the answer point at these verified spans. */
  span_citations?: Citation[]
  grounding?: GroundingReport
  provider?: string
  /** Stable reopen id — URL becomes ``/ask/{saved_id}``. */
  saved_id?: string
  saved?: boolean
  query?: string
  scope?: string | null
  scope_type?: string | null
  [key: string]: unknown
}
