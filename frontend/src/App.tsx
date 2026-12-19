import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  BookOpen, Boxes, BriefcaseMedical, ChevronLeft, ChevronRight, FileSearch,
  Download, Gauge, Library, ListChecks, ListTree, LogOut, Pause, Play, RotateCcw,
  Search, Settings, Upload, ZoomIn, ZoomOut,
} from "lucide-react";
import { FormEvent, useEffect, useMemo, useState } from "react";
import { api, authenticatedImageUrl, downloadAuthenticated, hasAccessToken, setTokens, uploadAuthenticated, type TokenPair } from "./api/client";
import type { Book, Chunk, Job, OCRLine, Page, ReviewQueueItem, SearchHit } from "./types";

type Screen = "dashboard" | "books" | "upload" | "review" | "queue" | "structure" | "chunks" | "terminology" | "search" | "jobs" | "settings";
const screenLabels: Record<Screen, string> = {
  dashboard: "Tổng quan", books: "Thư viện sách", upload: "Upload tài liệu",
  review: "Kiểm duyệt OCR", queue: "Review Queue", structure: "Cấu trúc sách", chunks: "Quản lý Chunk",
  terminology: "Từ điển thuật ngữ", search: "Tìm kiếm ngữ nghĩa",
  jobs: "Tiến trình xử lý", settings: "Thiết lập hệ thống",
};

function Login({ onLogin }: { onLogin: () => void }) {
  const [email, setEmail] = useState("admin@example.local");
  const [password, setPassword] = useState("");
  const mutation = useMutation({
    mutationFn: () => api<TokenPair>("/auth/login", { method: "POST", body: JSON.stringify({ email, password }) }),
    onSuccess: (data) => { setTokens(data); onLogin(); },
  });
  return <div className="login-wrap"><form className="login form-grid" onSubmit={(event) => { event.preventDefault(); mutation.mutate(); }}>
    <div><h1>Thư khố Đông y</h1><p className="muted">Hệ thống số hóa và kiểm duyệt tri thức y học phương Đông</p></div>
    <label>Email quản trị</label><input className="input" type="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
    <label>Mật khẩu</label><input className="input" type="password" value={password} onChange={(e) => setPassword(e.target.value)} required />
    {mutation.error && <div className="error">{mutation.error.message}</div>}
    <button className="btn" disabled={mutation.isPending}>{mutation.isPending ? "Đang đăng nhập…" : "Đăng nhập"}</button>
  </form></div>;
}

function Status({ value }: { value: string }) { return <span className={`status ${value}`}>{value.replaceAll("_", " ")}</span>; }
function Header({ screen, children }: { screen: Screen; children?: React.ReactNode }) {
  return <div className="page-header"><div><h2>{screenLabels[screen]}</h2><div className="muted">Dữ liệu hiển thị trực tiếp từ hệ thống</div></div>{children}</div>;
}

function useBooks() {
  return useQuery({ queryKey: ["books"], queryFn: () => api<{ items: Book[]; total: number }>("/books?page_size=100") });
}

function Dashboard() {
  const jobs = useQuery({ queryKey: ["jobs"], queryFn: () => api<Job[]>("/jobs?limit=100"), refetchInterval: 1500 });
  const metrics = useQuery({ queryKey: ["dashboard-metrics"], queryFn: () => api<Record<string, number>>("/dashboard/metrics"), refetchInterval: 3000 });
  const values = [
    ["Tổng sách", metrics.data?.total_books ?? 0], ["Tổng số trang", metrics.data?.total_pages ?? 0],
    ["Trang OCR xong", metrics.data?.ocr_completed_pages ?? 0], ["Trang OCR lỗi", metrics.data?.ocr_failed_pages ?? 0],
    ["Dòng OCR", metrics.data?.total_ocr_lines ?? 0], ["Vector đã index", metrics.data?.total_indexed_vectors ?? 0],
    ["Issue chờ duyệt", metrics.data?.pending_review_issues ?? 0], ["Issue CRITICAL", metrics.data?.critical_review_issues ?? 0],
    ["Chunk VERIFIED", metrics.data?.verified_chunks ?? 0], ["Chunk chưa duyệt", metrics.data?.unreviewed_chunks ?? 0],
    ["Vector STALE", metrics.data?.stale_vectors ?? 0], ["Index job lỗi", metrics.data?.failed_indexing_jobs ?? 0],
  ];
  return <><Header screen="dashboard" /><div className="grid-cards">{values.map(([label, value]) => <div className="card" key={label}><div className="muted">{label}</div><div className="value">{value}</div></div>)}</div>
    <div className="panel" style={{ marginTop: 18 }}><h3>Tiến trình gần đây</h3><JobTable jobs={(jobs.data ?? []).slice(0, 8)} /></div></>;
}

function Books({ uploadMode = false }: { uploadMode?: boolean }) {
  type UploadResult = { file_id: string; sha256: string; size_bytes: number; mime_type: string; duplicate: boolean };
  const queryClient = useQueryClient();
  const books = useBooks();
  const [title, setTitle] = useState("");
  const [bookType, setBookType] = useState("GENERAL");
  const [selected, setSelected] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [uploaded, setUploaded] = useState<UploadResult | null>(null);
  const [uploadPercent, setUploadPercent] = useState<number | null>(null);
  const jobs = useQuery({ queryKey: ["jobs"], queryFn: () => api<Job[]>("/jobs?limit=200"), refetchInterval: 1500 });
  const activeStatus = (job: Job) => ["QUEUED", "PROCESSING", "PAUSED"].includes(job.status);
  const selectedJobs = (jobs.data ?? []).filter((job) => job.book_id === selected);
  const processingActive = (bookId: string) => (jobs.data ?? []).some((job) =>
    job.book_id === bookId && ["PROCESS", "OCR"].includes(job.job_type) && activeStatus(job));
  const createBook = (name: string) => api<Book>("/books", {
    method: "POST",
    body: JSON.stringify({ title: name, book_type: bookType, language: "vi" }),
  });
  const create = useMutation({
    mutationFn: () => createBook(title.trim()),
    onSuccess: (book) => { setSelected(book.id); setTitle(""); queryClient.invalidateQueries({ queryKey: ["books"] }); },
  });
  const upload = useMutation({
    mutationFn: async () => {
      if (!file) throw new Error("Chọn tệp để tải lên.");
      setUploadPercent(null);
      let bookId = selected;
      if (!bookId) {
        const name = title.trim() || file.name.replace(/\.[^.]+$/, "").trim() || file.name;
        const book = await createBook(name.slice(0, 500));
        bookId = book.id;
        setSelected(bookId);
        setTitle("");
        void queryClient.invalidateQueries({ queryKey: ["books"] });
      }
      return uploadAuthenticated<UploadResult>(`/books/${bookId}/upload`, file, setUploadPercent);
    },
    onSuccess: (result) => setUploaded(result),
  });
  const process = useMutation({
    mutationFn: (id: string) => api<Job>(`/books/${id}/process`, { method: "POST", body: "{}" }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["jobs"] }),
  });
  return <><Header screen={uploadMode ? "upload" : "books"} />
    <div className="panel"><div className="toolbar">
      <input className="input" placeholder="Tên sách mới" value={title} onChange={(e) => setTitle(e.target.value)} />
      <select className="select" value={bookType} onChange={(e) => setBookType(e.target.value)}>{["GENERAL", "CLASSICAL_MEDICINE", "DICTIONARY", "HERBAL_MEDICINE", "PRESCRIPTION", "ACUPUNCTURE", "MEDICAL_CASE", "TEXTBOOK"].map((x) => <option key={x}>{x}</option>)}</select>
      <button className="btn" disabled={!title.trim() || create.isPending || upload.isPending} onClick={() => create.mutate()}>{create.isPending ? "Đang tạo hồ sơ…" : "Tạo hồ sơ sách"}</button>
    </div>
    {create.error && <div className="error" role="alert">{create.error.message}</div>}
    {uploadMode && <div style={{ padding: 16, background: "#f4f8f7", borderRadius: 8, marginBottom: 16 }}>
      <h3 style={{ marginTop: 0 }}>Nhập tài liệu vào hệ thống</h3><p className="muted">Chọn PDF hoặc ảnh. Bạn có thể dùng hồ sơ có sẵn hoặc tạo hồ sơ mới khi tải tệp lên.</p>
      <div className="toolbar"><select aria-label="Hồ sơ sách" className="select" disabled={upload.isPending} value={selected} onChange={(e) => { setSelected(e.target.value); setUploaded(null); upload.reset(); }}><option value="">Tạo hồ sơ sách mới</option>{books.data?.items.map((book) => <option value={book.id} key={book.id}>{book.title}</option>)}</select>
      <input aria-label="Tệp tài liệu" className="input" type="file" disabled={upload.isPending} accept="application/pdf,image/jpeg,image/png,image/tiff" onChange={(e) => { setFile(e.target.files?.[0] ?? null); setUploaded(null); upload.reset(); }} />
      <button className="btn" disabled={!file || upload.isPending || create.isPending} onClick={() => upload.mutate()}>{upload.isPending && <span className="spinner" aria-hidden="true" />}{upload.isPending ? "Đang tải lên…" : selected ? "Tải lên tài liệu" : "Tạo hồ sơ và tải lên"}</button></div>
      {file && !uploaded && <div className="panel" style={{ boxShadow: "none", marginBottom: 12 }}><strong>Tệp đã chọn:</strong> {file.name}<div className="muted">{(file.size / 1024 / 1024).toFixed(2)} MB · {file.type || "Không xác định MIME"}</div></div>}
      {upload.isPending && <div className="upload-loading" role="status">
        <progress aria-label="Tiến độ truyền tệp" max={100} value={uploadPercent ?? undefined} style={{ width: "100%" }} />
        <div className="muted" style={{ marginTop: 8 }}>{uploadPercent === 100 ? "Đã gửi xong tệp. Máy chủ đang kiểm tra và lưu…" : uploadPercent === null ? "Đang chuẩn bị tải tệp…" : `Đang truyền tệp · ${uploadPercent}%`}</div>
      </div>}
      {uploaded && <div className="panel upload-success" style={{ boxShadow: "none", borderColor: "#79b9af" }}><div className="toolbar" style={{ justifyContent: "space-between" }}><div><strong>✓ Tài liệu đã được lưu</strong><div className="muted">{file?.name} · {(uploaded.size_bytes / 1024 / 1024).toFixed(2)} MB · {uploaded.mime_type}{uploaded.duplicate ? " · Bản trùng đã có sẵn" : ""}</div><div className="muted">Checksum: {uploaded.sha256.slice(0, 16)}…</div></div><button className="btn" disabled={process.isPending || processingActive(selected)} onClick={() => process.mutate(selected)}>{process.isPending && <span className="spinner" aria-hidden="true" />}{process.isPending ? "Đang gửi yêu cầu…" : processingActive(selected) ? "Đã có tác vụ xử lý" : "Phân tích và chạy OCR"}</button></div>{process.error && <div className="error">{process.error.message}</div>}</div>}
      {upload.error && <div className="error">Upload thất bại: {upload.error.message}</div>}
      {selected && <div className="panel">
        <h3>Tiến trình của sách đang chọn</h3>
        {jobs.error && <p className="error" role="alert">{jobs.error.message}</p>}
        {selectedJobs.length > 0 ? <JobTable jobs={selectedJobs.slice(0, 8)} /> : <p className="muted">{jobs.isPending ? "Đang đọc tiến trình…" : "Chưa có tác vụ xử lý cho sách này."}</p>}
      </div>}
    </div>}
    <table className="table"><thead><tr><th>Tên sách</th><th>Tác giả</th><th>Loại</th><th>Ngôn ngữ</th><th>Trạng thái</th><th></th></tr></thead><tbody>
      {books.data?.items.map((book) => <tr key={book.id}><td><strong>{book.title}</strong>{book.han_title && <div>{book.han_title}</div>}</td><td>{book.author ?? "—"}</td><td>{book.book_type}</td><td>{book.language}</td><td><Status value={book.status} /></td><td><button className="btn secondary" disabled={process.isPending || processingActive(book.id)} onClick={() => { setSelected(book.id); setUploaded(null); process.mutate(book.id); }}>{processingActive(book.id) ? "Đã có tác vụ xử lý" : "Phân tích"}</button></td></tr>)}
    </tbody></table>{!books.data?.items.length && <div className="empty">Chưa có sách. Tạo hồ sơ để bắt đầu.</div>}</div></>;
}

function useObjectUrl(pageId: string | undefined) {
  const [url, setUrl] = useState<string>();
  useEffect(() => { let current = ""; if (!pageId) { setUrl(undefined); return; } authenticatedImageUrl(`/pages/${pageId}/image`).then((value) => { current = value; setUrl(value); }).catch(() => setUrl(undefined)); return () => { if (current) URL.revokeObjectURL(current); }; }, [pageId]);
  return url;
}

function PageThumbnail({ pageId }: { pageId: string }) { const url = useObjectUrl(pageId); return url ? <img className="thumbnail" src={url} alt="" /> : <span className="thumbnail placeholder" />; }

type ReviewTarget = { bookId: string; pageId: string; lineId?: string };

function OCRReview({ target }: { target?: ReviewTarget }) {
  const queryClient = useQueryClient(); const books = useBooks();
  const [bookId, setBookId] = useState(""); const [pageId, setPageId] = useState(""); const [selectedLine, setSelectedLine] = useState(""); const [zoom, setZoom] = useState(1);
  const [pageStart, setPageStart] = useState(1); const [pageEnd, setPageEnd] = useState(1);
  useEffect(() => { if (target) { setBookId(target.bookId); setPageId(target.pageId); setSelectedLine(target.lineId ?? ""); } }, [target]);
  const pages = useQuery({ queryKey: ["pages", bookId], queryFn: () => api<Page[]>(`/books/${bookId}/pages?limit=200`), enabled: Boolean(bookId) });
  useEffect(() => { if (!pageId && pages.data?.[0]) setPageId(pages.data[0].id); }, [pages.data, pageId]);
  useEffect(() => { if (pages.data?.length) { setPageStart(1); setPageEnd(pages.data.at(-1)?.page_number ?? 1); } }, [pages.data]);
  const summary = useQuery({ queryKey: ["book-summary", bookId], queryFn: () => api<{ total_pages: number; ocr_completed_pages: number; issue_count: number }>(`/books/${bookId}/summary`), enabled: Boolean(bookId), refetchInterval: 2000 });
  const lines = useQuery({ queryKey: ["ocr", pageId], queryFn: () => api<OCRLine[]>(`/pages/${pageId}/ocr`), enabled: Boolean(pageId) });
  const qa = useQuery({ queryKey: ["qa", pageId], queryFn: () => api<{ coverage_issues: Array<{ id: string; issue_type: string; severity: string; polygon: number[][] }>; critical_fields: Array<{ id: string; line_id: string; field_type: string; raw_value: string; verified: boolean }>; candidates: Array<{ id: string; raw_text: string; confidence: number | null; selected: boolean; polygon: number[][]; language: string }> }>(`/pages/${pageId}/qa`), enabled: Boolean(pageId) });
  const imageUrl = useObjectUrl(pageId); const page = pages.data?.find((item) => item.id === pageId);
  const runOcr = useMutation({ mutationFn: (range?: { start: number; end: number }) => api<Job>(`/books/${bookId}/ocr`, { method: "POST", body: JSON.stringify(range ? { page_start: range.start, page_end: range.end, auto_pipeline: true } : { auto_pipeline: true }) }), onSuccess: () => queryClient.invalidateQueries({ queryKey: ["jobs"] }) });
  const retryPage = useMutation({ mutationFn: () => api<Job>(`/pages/${pageId}/retry`, { method: "POST" }), onSuccess: () => queryClient.invalidateQueries({ queryKey: ["jobs"] }) });
  const history = useQuery({ queryKey: ["ocr-history", selectedLine], queryFn: () => api<Array<{ id: string; previous_text: string | null; new_text: string; reason: string | null; created_at: string }>>(`/ocr-lines/${selectedLine}/history`), enabled: Boolean(selectedLine) });
  const save = useMutation({
    mutationFn: ({ line, text, verify }: { line: OCRLine; text: string; verify: boolean }) => {
      const nextStatus = !verify ? line.review_status : ["UNREVIEWED", "NEEDS_REVIEW"].includes(line.review_status) ? "NEEDS_SECOND_REVIEW" : line.review_status === "NEEDS_SECOND_REVIEW" ? "VERIFIED" : line.review_status;
      return api<OCRLine>(`/ocr-lines/${line.id}`, { method: "PATCH", body: JSON.stringify({ corrected_text: text, version: line.version, review_status: nextStatus, verify_critical_fields: nextStatus === "VERIFIED" }) });
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["ocr", pageId] }),
  });
  useEffect(() => { const handler = (event: KeyboardEvent) => { if (event.altKey && event.key === "ArrowRight") { const index = pages.data?.findIndex((x) => x.id === pageId) ?? -1; const next = pages.data?.[index + 1]; if (next) setPageId(next.id); } if (event.altKey && event.key === "ArrowLeft") { const index = pages.data?.findIndex((x) => x.id === pageId) ?? -1; const prev = pages.data?.[index - 1]; if (prev) setPageId(prev.id); } }; window.addEventListener("keydown", handler); return () => window.removeEventListener("keydown", handler); }, [pages.data, pageId]);
  return <><Header screen="review"><div className="toolbar wrap"><select className="select" value={bookId} onChange={(e) => { setBookId(e.target.value); setPageId(""); }}><option value="">Chọn sách</option>{books.data?.items.map((book) => <option key={book.id} value={book.id}>{book.title}</option>)}</select>{bookId && <><span className="muted">{summary.data?.ocr_completed_pages ?? 0}/{summary.data?.total_pages ?? 0} trang OCR · {summary.data?.issue_count ?? 0} issue</span><input className="input page-number" type="number" min="1" value={pageStart} onChange={(e) => setPageStart(Number(e.target.value))} /><span>→</span><input className="input page-number" type="number" min={pageStart} value={pageEnd} onChange={(e) => setPageEnd(Number(e.target.value))} /><button className="btn" disabled={runOcr.isPending} onClick={() => runOcr.mutate({ start: pageStart, end: pageEnd })}>{runOcr.isPending && <span className="spinner" />}OCR khoảng trang</button><button className="btn secondary" disabled={runOcr.isPending} onClick={() => runOcr.mutate(undefined)}>OCR toàn bộ</button><button className="btn secondary" disabled={!pageId || retryPage.isPending} onClick={() => retryPage.mutate()}><RotateCcw size={15} /> OCR lại trang</button><button className="btn secondary" onClick={() => void downloadAuthenticated(`/books/${bookId}/export?format=txt&mode=all`, "book.txt")}><Download size={15} /> TXT</button><button className="btn secondary" onClick={() => void downloadAuthenticated(`/books/${bookId}/export?format=json&mode=all`, "book.json")}><Download size={15} /> JSON</button></>}<button className="btn secondary" onClick={() => setZoom(Math.max(.5, zoom - .1))}><ZoomOut size={16} /></button><button className="btn secondary" onClick={() => setZoom(Math.min(3, zoom + .1))}><ZoomIn size={16} /></button></div></Header>
    {(runOcr.error || retryPage.error) && <div className="error">{runOcr.error?.message ?? retryPage.error?.message}</div>}
    <div className="review"><div className="review-panel page-list">{pages.data?.map((item) => <button className={item.id === pageId ? "active" : ""} onClick={() => { setPageId(item.id); setSelectedLine(""); }} key={item.id}><PageThumbnail pageId={item.id} /><span className="page-meta"><strong>Trang {item.page_number}</strong><small>{item.issue_count} issue · text {(100 * (item.text_quality_score ?? 0)).toFixed(0)}%</small></span><Status value={item.review_status} /></button>)}</div>
      <div className="review-panel" style={{ background: "#d9dfde", padding: 20 }}><div className="scan" style={{ transform: `scale(${zoom})`, width: `${100 / zoom}%` }}>{imageUrl && <img src={imageUrl} alt={`Trang ${page?.page_number ?? ""}`} />}{page?.original_width && page.original_height && <svg viewBox={`0 0 ${page.original_width} ${page.original_height}`} preserveAspectRatio="none">{lines.data?.map((line) => <polygon key={line.id} points={line.polygon.map((point) => point.join(",")).join(" ")} className={`line-box ${line.confidence < .85 ? "low" : line.confidence < .95 ? "medium" : ""} ${selectedLine === line.id ? "selected" : ""}`} onClick={() => setSelectedLine(line.id)} />)}{qa.data?.coverage_issues.map((issue) => <polygon key={issue.id} points={issue.polygon.map((point) => point.join(",")).join(" ")} className="coverage-box"><title>{issue.issue_type}</title></polygon>)}</svg>}</div></div>
      <div className="review-panel"><div className="line-editor"><strong>QA độc lập</strong><div className="muted">{qa.data?.coverage_issues.length ?? 0} vùng nghi ngờ thiếu chữ · {qa.data?.critical_fields.filter((x) => !x.verified).length ?? 0} trường y học chưa xác minh · {qa.data?.candidates.length ?? 0} candidate được lưu</div>{qa.data?.coverage_issues.map((issue) => <div className="error" key={issue.id}>{issue.issue_type} · {issue.severity}</div>)}{selectedLine && <details><summary>Candidate và lịch sử dòng đang chọn</summary><div className="candidate-list">{qa.data?.candidates.filter((candidate) => lines.data?.find((line) => line.id === selectedLine && polygonsOverlap(line.polygon, candidate.polygon))).map((candidate) => <div key={candidate.id}><strong>{((candidate.confidence ?? 0) * 100).toFixed(1)}%</strong> · {candidate.raw_text}</div>)}</div>{history.data?.map((revision) => <div className="history-item" key={revision.id}><small>{new Date(revision.created_at).toLocaleString("vi-VN")}</small><div>{revision.previous_text ?? "—"} → {revision.new_text}</div></div>)}</details>}</div>{lines.data?.map((line) => <LineEditor key={line.id} line={line} active={selectedLine === line.id} onSelect={() => setSelectedLine(line.id)} onSave={(text, verify) => save.mutate({ line, text, verify })} />)}{save.error && <div className="error">{save.error.message}</div>}{!lines.data?.length && <div className="empty">Trang chưa có kết quả OCR.</div>}</div></div></>;
}

function polygonsOverlap(left: number[][], right: number[][]) { const bounds = (polygon: number[][]) => ({ x1: Math.min(...polygon.map((p) => p[0])), y1: Math.min(...polygon.map((p) => p[1])), x2: Math.max(...polygon.map((p) => p[0])), y2: Math.max(...polygon.map((p) => p[1])) }); const a = bounds(left); const b = bounds(right); return Math.max(0, Math.min(a.x2, b.x2) - Math.max(a.x1, b.x1)) * Math.max(0, Math.min(a.y2, b.y2) - Math.max(a.y1, b.y1)) > 0; }

function ReviewQueue({ onOpen }: { onOpen: (target: ReviewTarget) => void }) {
  const books = useBooks(); const [bookId, setBookId] = useState(""); const [priority, setPriority] = useState(""); const [maxConfidence, setMaxConfidence] = useState(1);
  const params = new URLSearchParams({ limit: "500", max_confidence: String(maxConfidence) }); if (bookId) params.set("book_id", bookId); if (priority) params.set("priority", priority);
  const queue = useQuery({ queryKey: ["review-queue", bookId, priority, maxConfidence], queryFn: () => api<ReviewQueueItem[]>(`/review-queue?${params}`), refetchInterval: 3000 });
  return <><Header screen="queue"><div className="toolbar"><select className="select" value={bookId} onChange={(event) => setBookId(event.target.value)}><option value="">Tất cả sách</option>{books.data?.items.map((book) => <option value={book.id} key={book.id}>{book.title}</option>)}</select><select className="select" value={priority} onChange={(event) => setPriority(event.target.value)}><option value="">Mọi ưu tiên</option>{["CRITICAL", "HIGH", "MEDIUM", "LOW"].map((value) => <option key={value}>{value}</option>)}</select><label className="muted">Confidence ≤ {(maxConfidence * 100).toFixed(0)}%</label><input type="range" min="0" max="1" step="0.05" value={maxConfidence} onChange={(event) => setMaxConfidence(Number(event.target.value))} /></div></Header><div className="panel"><div className="queue-summary">{queue.data?.length ?? 0} issue chưa xử lý · CRITICAL luôn hiển thị trước</div><table className="table"><thead><tr><th>Ưu tiên</th><th>Trang/dòng</th><th>Nội dung</th><th>Lỗi</th><th>Confidence</th><th></th></tr></thead><tbody>{queue.data?.map((item) => <tr key={`${item.kind}-${item.id}`}><td><span className={`priority ${item.priority}`}>{item.priority}</span></td><td>Trang {item.page_number}<br /><small>Dòng {item.line_index + 1}</small></td><td>{item.text}</td><td><strong>{item.issue_type}</strong><div className="muted">{item.message}</div></td><td>{(item.confidence * 100).toFixed(1)}%</td><td><button className="btn secondary" onClick={() => onOpen({ bookId: item.book_id, pageId: item.page_id, lineId: item.line_id })}>Mở đúng vùng</button></td></tr>)}</tbody></table>{!queue.data?.length && <div className="empty">Không có issue phù hợp bộ lọc.</div>}</div></>;
}

function LineEditor({ line, active, onSelect, onSave }: { line: OCRLine; active: boolean; onSelect: () => void; onSave: (text: string, verify: boolean) => void }) {
  const [text, setText] = useState(line.corrected_text ?? line.normalized_text);
  useEffect(() => setText(line.corrected_text ?? line.normalized_text), [line]);
  const actionLabel = line.review_status === "NEEDS_SECOND_REVIEW" ? "Xác nhận lượt hai" : ["UNREVIEWED", "NEEDS_REVIEW"].includes(line.review_status) ? "Xác nhận lượt một" : "Lưu trạng thái";
  return <div className={`line-editor ${active ? "active" : ""}`} onClick={onSelect}><div className="toolbar" style={{ justifyContent: "space-between", marginBottom: 8 }}><small>Dòng {line.line_index + 1} · {(line.confidence * 100).toFixed(1)}% (không phải xác suất đúng)</small><Status value={line.review_status} /></div><textarea className="textarea" value={text} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => { if (e.ctrlKey && e.key === "Enter") onSave(text, true); if (e.ctrlKey && e.key.toLowerCase() === "s") { e.preventDefault(); onSave(text, false); } }} /><div className="muted" style={{ margin: "6px 0" }}>Nguyên văn OCR: {line.raw_text}</div><div className="toolbar"><button className="btn secondary" onClick={() => onSave(text, false)}>Lưu</button><button className="btn" onClick={() => onSave(text, true)}>{actionLabel}</button></div></div>;
}

function Chunks() {
  const books = useBooks(); const [bookId, setBookId] = useState("");
  const chunks = useQuery({ queryKey: ["chunks", bookId], queryFn: () => api<Chunk[]>(`/books/${bookId}/chunks?limit=200`), enabled: Boolean(bookId) });
  const [selected, setSelected] = useState<string>(); const item = chunks.data?.find((x) => x.id === selected) ?? chunks.data?.[0];
  return <><Header screen="chunks"><select className="select" value={bookId} onChange={(e) => setBookId(e.target.value)}><option value="">Chọn sách</option>{books.data?.items.map((book) => <option value={book.id} key={book.id}>{book.title}</option>)}</select></Header><div style={{ display: "grid", gridTemplateColumns: "330px 1fr", gap: 16 }}><div className="panel">{chunks.data?.map((chunk) => <button key={chunk.id} className="btn secondary" style={{ width: "100%", marginBottom: 7, textAlign: "left" }} onClick={() => setSelected(chunk.id)}>{chunk.title || `${chunk.content_type} · tr. ${chunk.page_start}`}</button>)}</div><div className="panel">{item ? <><h3>{item.title ?? "Chunk không tiêu đề"}</h3><div className="toolbar"><Status value={item.review_status} /><span className="muted">{item.token_count} token · trang {item.page_start}–{item.page_end}</span></div><pre style={{ whiteSpace: "pre-wrap", font: "inherit", lineHeight: 1.7 }}>{item.content}</pre><hr /><h4>Preview embedding</h4><div className="muted">Loại: {item.content_type}</div><p>{item.content}</p></> : <div className="empty">Chọn sách để xem chunk thật.</div>}</div></div></>;
}

function Terminology() {
  const queryClient = useQueryClient(); const [query, setQuery] = useState(""); const [name, setName] = useState(""); const [hanzi, setHanzi] = useState("");
  const terms = useQuery({ queryKey: ["terms", query], queryFn: () => api<Array<{ id: string; canonical_name: string; hanzi: string | null; term_type: string; verified: boolean }>>(`/terminology?limit=200&query=${encodeURIComponent(query)}`) });
  const create = useMutation({ mutationFn: () => api("/terminology", { method: "POST", body: JSON.stringify({ canonical_name: name, hanzi: hanzi || null, term_type: "CONCEPT", aliases: [], verified: false }) }), onSuccess: () => { setName(""); setHanzi(""); queryClient.invalidateQueries({ queryKey: ["terms"] }); } });
  return <><Header screen="terminology" /><div className="panel"><div className="toolbar"><input className="input" placeholder="Tìm thuật ngữ" value={query} onChange={(e) => setQuery(e.target.value)} /><input className="input" placeholder="Tên chuẩn mới" value={name} onChange={(e) => setName(e.target.value)} /><input className="input" placeholder="Chữ Hán" value={hanzi} onChange={(e) => setHanzi(e.target.value)} /><button className="btn" disabled={!name} onClick={() => create.mutate()}>Thêm</button></div><table className="table"><thead><tr><th>Tên chuẩn</th><th>Chữ Hán</th><th>Loại</th><th>Xác minh</th></tr></thead><tbody>{terms.data?.map((term) => <tr key={term.id}><td>{term.canonical_name}</td><td>{term.hanzi ?? "—"}</td><td>{term.term_type}</td><td>{term.verified ? "Đã xác minh" : "Chờ xác minh"}</td></tr>)}</tbody></table></div></>;
}

function SearchPage() {
  const books = useBooks(); const [query, setQuery] = useState(""); const [bookId, setBookId] = useState(""); const [hybrid, setHybrid] = useState(true); const [mode, setMode] = useState<"quality" | "standard" | "research">("standard"); const [results, setResults] = useState<SearchHit[]>([]);
  const search = useMutation({ mutationFn: () => api<SearchHit[]>(hybrid ? "/search/hybrid" : "/search", { method: "POST", body: JSON.stringify({ query, book_id: bookId || null, limit: 10, mode }) }), onSuccess: setResults });
  const submit = (event: FormEvent) => { event.preventDefault(); if (query) search.mutate(); };
  return <><Header screen="search" /><form className="panel toolbar" onSubmit={submit}><input className="input" style={{ flex: 1 }} placeholder="Ví dụ: Thận khí được đề cập ở đâu?" value={query} onChange={(e) => setQuery(e.target.value)} /><select className="select" value={bookId} onChange={(e) => setBookId(e.target.value)}><option value="">Tất cả sách</option>{books.data?.items.map((book) => <option key={book.id} value={book.id}>{book.title}</option>)}</select><select className="select" value={mode} onChange={(event) => setMode(event.target.value as typeof mode)}><option value="quality">Quality · chỉ VERIFIED</option><option value="standard">Standard · loại critical</option><option value="research">Research · gồm UNCERTAIN</option></select><label><input type="checkbox" checked={hybrid} onChange={(e) => setHybrid(e.target.checked)} /> Hybrid</label><button className="btn">Tìm kiếm</button></form>{search.error && <div className="error">{search.error.message}</div>}<div style={{ display: "grid", gap: 12, marginTop: 16 }}>{results.map((hit) => <article className="panel" key={hit.chunk_id}><div className="toolbar"><strong>{hit.title ?? hit.content_type}</strong><Status value={hit.review_status} /><span className="muted">Trang {hit.page_start}–{hit.page_end} · {hit.retrieval_method} · điểm xếp hạng {hit.score.toFixed(4)}</span></div>{hit.warning && <div className="warning">⚠ {hit.warning}</div>}<p style={{ lineHeight: 1.65 }}>{hit.content}</p></article>)}</div></>;
}

function JobTable({ jobs, onAction }: { jobs: Job[]; onAction?: (job: Job, action: "pause" | "resume" | "retry") => void }) { return <table className="table"><thead><tr><th>Loại</th><th>Trạng thái</th><th>Tiến độ</th><th>Thời gian</th><th>Lỗi an toàn</th><th></th></tr></thead><tbody>{jobs.map((job) => <tr key={job.id}><td>{job.job_type}</td><td><Status value={job.status} /></td><td style={{ minWidth: 190 }}><div className="progress"><span style={{ width: `${job.progress * 100}%` }} /></div><small>{Math.round(job.progress * 100)}% · {job.current_item}/{job.total_items || "?"}</small></td><td>{new Date(job.created_at).toLocaleString("vi-VN")}</td><td className="error-text">{job.safe_error ?? "—"}</td><td>{onAction && <div className="toolbar compact">{["QUEUED", "PROCESSING"].includes(job.status) && <button title="Tạm dừng" className="icon-btn" onClick={() => onAction(job, "pause")}><Pause size={15} /></button>}{job.status === "PAUSED" && <button title="Tiếp tục" className="icon-btn" onClick={() => onAction(job, "resume")}><Play size={15} /></button>}{["FAILED", "CANCELLED"].includes(job.status) && <button title="Thử lại" className="icon-btn" onClick={() => onAction(job, "retry")}><RotateCcw size={15} /></button>}</div>}</td></tr>)}</tbody></table>; }
function Jobs() { const queryClient = useQueryClient(); const jobs = useQuery({ queryKey: ["jobs"], queryFn: () => api<Job[]>("/jobs?limit=200"), refetchInterval: 1000 }); const action = useMutation({ mutationFn: ({ job, kind }: { job: Job; kind: "pause" | "resume" | "retry" }) => api<Job>(`/jobs/${job.id}/${kind}`, { method: "POST" }), onSuccess: () => queryClient.invalidateQueries({ queryKey: ["jobs"] }) }); return <><Header screen="jobs"><span className="live-indicator"><span /> Cập nhật mỗi giây</span></Header>{action.error && <div className="error">{action.error.message}</div>}<div className="panel"><JobTable jobs={jobs.data ?? []} onAction={(job, kind) => action.mutate({ job, kind })} /></div></>; }

function Structure() { const books = useBooks(); return <><Header screen="structure" /><div className="panel"><div className="toolbar"><select className="select"><option>Chọn sách</option>{books.data?.items.map((b) => <option key={b.id}>{b.title}</option>)}</select></div><div className="empty"><ListTree size={40} style={{ margin: "auto" }} /><p>Cấu trúc Book → Volume → Chapter → Section sẽ xuất hiện sau khi parser hoàn tất.</p></div></div></>; }
type UserAccount = { id: string; email: string; is_active: boolean; role: "admin" | "editor" | "reviewer" | "viewer"; permissions: string[] };

function SettingsPage() {
  const queryClient = useQueryClient();
  const me = useQuery({ queryKey: ["me"], queryFn: () => api<UserAccount>("/auth/me") });
  const canManageUsers = me.data?.permissions.includes("*") || me.data?.permissions.includes("users:manage");
  const users = useQuery({ queryKey: ["users"], queryFn: () => api<UserAccount[]>("/users"), enabled: Boolean(canManageUsers) });
  const [email, setEmail] = useState(""); const [password, setPassword] = useState(""); const [role, setRole] = useState<UserAccount["role"]>("viewer");
  const create = useMutation({
    mutationFn: () => api<UserAccount>("/users", { method: "POST", body: JSON.stringify({ email, password, role }) }),
    onSuccess: () => { setEmail(""); setPassword(""); queryClient.invalidateQueries({ queryKey: ["users"] }); },
  });
  const update = useMutation({
    mutationFn: ({ id, values }: { id: string; values: Partial<Pick<UserAccount, "role" | "is_active">> }) => api<UserAccount>(`/users/${id}`, { method: "PATCH", body: JSON.stringify(values) }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["users"] }),
  });
  return <><Header screen="settings" /><div className="panel"><h3>Tài khoản hiện tại</h3><p>{me.data ? <><strong>{me.data.email}</strong> · {me.data.role}</> : "Đang tải…"}</p><p className="muted">API không tải model AI. OCR và embedding chỉ chạy trong worker chuyên dụng.</p></div>
    {canManageUsers && <div className="panel" style={{ marginTop: 16 }}><h3>Người dùng và phân quyền</h3><form className="toolbar" onSubmit={(event) => { event.preventDefault(); create.mutate(); }}><input className="input" type="email" placeholder="Email" value={email} onChange={(event) => setEmail(event.target.value)} required /><input className="input" type="password" minLength={12} placeholder="Mật khẩu (tối thiểu 12 ký tự)" value={password} onChange={(event) => setPassword(event.target.value)} required /><select className="select" value={role} onChange={(event) => setRole(event.target.value as UserAccount["role"])}>{["viewer", "editor", "reviewer", "admin"].map((value) => <option key={value}>{value}</option>)}</select><button className="btn" disabled={create.isPending}>Tạo người dùng</button></form>{create.error && <div className="error">{create.error.message}</div>}<table className="table"><thead><tr><th>Email</th><th>Vai trò</th><th>Trạng thái</th><th>Thao tác</th></tr></thead><tbody>{users.data?.map((account) => <tr key={account.id}><td>{account.email}</td><td><select className="select" value={account.role} onChange={(event) => update.mutate({ id: account.id, values: { role: event.target.value as UserAccount["role"] } })}>{["viewer", "editor", "reviewer", "admin"].map((value) => <option key={value}>{value}</option>)}</select></td><td>{account.is_active ? "Hoạt động" : "Đã khóa"}</td><td><button className={`btn ${account.is_active ? "danger" : "secondary"}`} disabled={account.id === me.data?.id || update.isPending} onClick={() => update.mutate({ id: account.id, values: { is_active: !account.is_active } })}>{account.is_active ? "Khóa" : "Mở khóa"}</button></td></tr>)}</tbody></table>{users.error && <div className="error">{users.error.message}</div>}</div>}
    {me.data && !canManageUsers && <div className="panel" style={{ marginTop: 16 }}><p className="muted">Chỉ quản trị viên có quyền quản lý người dùng.</p></div>}</>;
}

export default function App() {
  const [authenticated, setAuthenticated] = useState(hasAccessToken()); const [screen, setScreen] = useState<Screen>("dashboard");
  const [reviewTarget, setReviewTarget] = useState<ReviewTarget>();
  useEffect(() => { const expired = () => setAuthenticated(false); window.addEventListener("auth-expired", expired); return () => window.removeEventListener("auth-expired", expired); }, []);
  if (!authenticated) return <Login onLogin={() => setAuthenticated(true)} />;
  const nav: Array<[Screen, React.ElementType]> = [["dashboard", Gauge], ["books", Library], ["upload", Upload], ["review", FileSearch], ["queue", ListChecks], ["structure", ListTree], ["chunks", Boxes], ["terminology", BriefcaseMedical], ["search", Search], ["jobs", BookOpen], ["settings", Settings]];
  const body = { dashboard: <Dashboard />, books: <Books />, upload: <Books uploadMode />, review: <OCRReview target={reviewTarget} />, queue: <ReviewQueue onOpen={(target) => { setReviewTarget(target); setScreen("review"); }} />, structure: <Structure />, chunks: <Chunks />, terminology: <Terminology />, search: <SearchPage />, jobs: <Jobs />, settings: <SettingsPage /> }[screen];
  const logout = async () => { try { await api<void>("/auth/logout", { method: "POST" }); } finally { setTokens(null); setAuthenticated(false); } };
  return <div className="shell"><aside className="sidebar"><div className="brand"><h1>Thư khố Đông y</h1><p>Knowledge Base · Phase 1</p></div><nav className="nav">{nav.map(([key, Icon]) => <button key={key} className={screen === key ? "active" : ""} onClick={() => setScreen(key)}><Icon size={18} />{screenLabels[key]}</button>)}<button onClick={() => void logout()}><LogOut size={18} />Đăng xuất</button></nav></aside><main className="content">{body}</main></div>;
}

