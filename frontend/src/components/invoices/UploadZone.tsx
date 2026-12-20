import { useEffect, useRef, useState } from "react";
import { AlertTriangle, CheckCircle2, FileUp } from "lucide-react";
import { api } from "../../lib/api";
import type { InvoiceDetail } from "../../types";
import { Button, Spinner } from "../ui";

const ACCEPT = "application/pdf,image/png,image/jpeg,image/webp";
const MAX_BYTES = 10 * 1024 * 1024;

interface Upload {
  key: string;
  name: string;
  state: "reading" | "done" | "error";
  startedAt: number;
  invoice?: InvoiceDetail;
  error?: string;
}

export default function UploadZone({
  onUploaded,
  onOpen,
}: {
  onUploaded: () => void;
  onOpen: (id: number) => void;
}) {
  const [uploads, setUploads] = useState<Upload[]>([]);
  const [dragging, setDragging] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  const update = (key: string, patch: Partial<Upload>) =>
    setUploads((all) => all.map((u) => (u.key === key ? { ...u, ...patch } : u)));

  const handleFiles = async (files: FileList | File[]) => {
    const list = Array.from(files);
    const queued: Upload[] = list.map((f, i) => ({
      key: `${Date.now()}-${i}-${f.name}`,
      name: f.name,
      state: "reading",
      startedAt: Date.now(),
    }));
    setUploads((all) => [...queued, ...all].slice(0, 8));
    // One at a time: keeps the order predictable and the model's rate limits happy.
    for (const [i, file] of list.entries()) {
      const key = queued[i].key;
      update(key, { startedAt: Date.now() });
      if (!ACCEPT.split(",").includes(file.type)) {
        update(key, { state: "error", error: "Not a PDF or image. Upload a PDF, PNG, JPEG or WebP." });
        continue;
      }
      if (file.size > MAX_BYTES) {
        update(key, { state: "error", error: "Larger than 10 MB." });
        continue;
      }
      try {
        const invoice = await api.uploadInvoice(file);
        update(key, { state: "done", invoice });
        onUploaded();
      } catch (e) {
        update(key, { state: "error", error: (e as Error).message });
      }
    }
  };

  return (
    <div className="space-y-3">
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          if (e.dataTransfer.files.length) handleFiles(e.dataTransfer.files);
        }}
        className={`flex flex-col items-center justify-center gap-3 rounded-[10px] border-2 border-dashed px-6 py-8 text-center transition-colors sm:flex-row sm:justify-between sm:text-left ${
          dragging ? "border-accent bg-accent-soft" : "border-line-strong bg-panel"
        }`}
      >
        <div className="flex items-center gap-3">
          <FileUp className={`h-8 w-8 shrink-0 ${dragging ? "text-link" : "text-faint"}`} aria-hidden />
          <div>
            <p className="font-medium">Drop supplier invoices here</p>
            <p className="text-[13px] text-muted">PDF, PNG, JPEG or WebP, up to 10 MB. Photos from a phone work.</p>
          </div>
        </div>
        <Button variant="primary" onClick={() => inputRef.current?.click()}>
          Choose files
        </Button>
        <input
          ref={inputRef}
          type="file"
          accept={ACCEPT}
          multiple
          hidden
          onChange={(e) => {
            if (e.target.files?.length) handleFiles(e.target.files);
            e.target.value = "";
          }}
        />
      </div>

      {uploads.length > 0 && (
        <ul aria-live="polite" className="divide-y divide-line overflow-hidden rounded-[10px] border border-line bg-panel">
          {uploads.map((u) => (
            <UploadRow key={u.key} upload={u} onOpen={onOpen} />
          ))}
        </ul>
      )}
    </div>
  );
}

function UploadRow({ upload: u, onOpen }: { upload: Upload; onOpen: (id: number) => void }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (u.state !== "reading") return;
    const t = setInterval(() => setNow(Date.now()), 200);
    return () => clearInterval(t);
  }, [u.state]);

  return (
    <li className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2.5 text-sm">
      {u.state === "reading" && <Spinner className="h-4 w-4 text-link" />}
      {u.state === "done" && <CheckCircle2 className="h-4 w-4 text-good" aria-hidden />}
      {u.state === "error" && <AlertTriangle className="h-4 w-4 text-bad" aria-hidden />}
      <span className="min-w-0 max-w-[40%] truncate font-medium" title={u.name}>
        {u.name}
      </span>
      <span className="min-w-0 flex-1 truncate text-muted">
        {u.state === "reading" && `Reading the invoice… ${((now - u.startedAt) / 1000).toFixed(1)} s`}
        {u.state === "done" &&
          u.invoice &&
          `${u.invoice.supplier ?? u.invoice.printed_supplier}, ${u.invoice.invoice_number}: ${
            u.invoice.blocking_count
              ? `${u.invoice.blocking_count} to fix`
              : u.invoice.warning_count
                ? `${u.invoice.warning_count} to check`
                : "ready to approve"
          }`}
        {u.state === "error" && <span className="text-bad">{u.error}</span>}
      </span>
      {u.state === "done" && u.invoice && (
        <Button size="sm" onClick={() => onOpen(u.invoice!.id)}>
          Review
        </Button>
      )}
    </li>
  );
}
