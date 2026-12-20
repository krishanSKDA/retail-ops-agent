import type { JsonSchemaProperty, ToolInfo } from "../../types";

export type FormValues = Record<string, string | boolean>;

interface Field {
  name: string;
  type: string;
  nullable: boolean;
  prop: JsonSchemaProperty;
}

/** Flattens `anyOf: [{type: X}, {type: "null"}]` (how Pydantic encodes Optional) into one field. */
function fieldsFor(tool: ToolInfo): Field[] {
  return Object.entries(tool.input_schema.properties ?? {}).map(([name, prop]) => {
    const variants = prop.anyOf ?? [prop];
    const nonNull = variants.find((v) => v.type !== "null") ?? prop;
    return {
      name,
      type: nonNull.enum ? "enum" : (nonNull.type ?? "string"),
      nullable: variants.some((v) => v.type === "null"),
      prop: { ...prop, ...nonNull, description: prop.description, default: prop.default },
    };
  });
}

export function defaultValues(tool: ToolInfo): FormValues {
  const values: FormValues = {};
  for (const f of fieldsFor(tool)) {
    const d = f.prop.default;
    values[f.name] = f.type === "boolean" ? Boolean(d) : d === null || d === undefined ? "" : String(d);
  }
  return values;
}

/** Converts form strings back into typed arguments. Empty optional fields are left out so the server
 * applies its defaults. Out-of-range numbers are sent as-is, to exercise server-side validation. */
export function toArguments(tool: ToolInfo, values: FormValues): Record<string, unknown> {
  const args: Record<string, unknown> = {};
  for (const f of fieldsFor(tool)) {
    const v = values[f.name];
    if (f.type === "boolean") {
      args[f.name] = v;
    } else if (v === "" || v === undefined) {
      if (f.type === "string" && !f.nullable && f.prop.default === "") args[f.name] = "";
    } else if (f.type === "integer" || f.type === "number") {
      args[f.name] = Number(v);
    } else {
      args[f.name] = v;
    }
  }
  return args;
}

export const inputClass =
  "h-9 w-full rounded-md border border-line-strong bg-panel px-3 text-sm text-ink outline-none transition-colors placeholder:text-faint hover:border-faint focus:border-accent focus:ring-3 focus:ring-accent-soft";

export default function SchemaForm({
  tool,
  values,
  onChange,
}: {
  tool: ToolInfo;
  values: FormValues;
  onChange: (values: FormValues) => void;
}) {
  const fields = fieldsFor(tool);
  if (fields.length === 0) return <p className="text-sm text-muted">This tool takes no inputs.</p>;

  const set = (name: string, value: string | boolean) => onChange({ ...values, [name]: value });

  return (
    <div className="grid gap-x-5 gap-y-4 sm:grid-cols-2">
      {fields.map((f) => {
        const id = `${tool.name}-${f.name}`;
        const hintId = `${id}-hint`;
        const range =
          f.prop.minimum !== undefined || f.prop.maximum !== undefined
            ? `${f.prop.minimum ?? "…"} to ${f.prop.maximum ?? "…"}`
            : null;
        return (
          <div key={f.name} className="space-y-1.5">
            <label htmlFor={id} className="flex items-baseline justify-between gap-2 text-[13px] font-medium">
              <span className="font-mono">{f.name}</span>
              <span className="font-normal text-faint">
                {[f.type === "enum" ? "choice" : f.type, range, f.nullable ? "optional" : null].filter(Boolean).join(", ")}
              </span>
            </label>
            {f.type === "enum" ? (
              <select
                id={id}
                aria-describedby={hintId}
                className={inputClass}
                value={String(values[f.name] ?? "")}
                onChange={(e) => set(f.name, e.target.value)}
              >
                {f.nullable && <option value="">None</option>}
                {f.prop.enum!.map((opt) => (
                  <option key={opt} value={opt}>
                    {opt}
                  </option>
                ))}
              </select>
            ) : f.type === "boolean" ? (
              <input
                id={id}
                aria-describedby={hintId}
                type="checkbox"
                className="h-4 w-4 accent-[var(--accent)]"
                checked={Boolean(values[f.name])}
                onChange={(e) => set(f.name, e.target.checked)}
              />
            ) : (
              <input
                id={id}
                aria-describedby={hintId}
                className={inputClass}
                type={f.type === "integer" || f.type === "number" ? "number" : "text"}
                value={String(values[f.name] ?? "")}
                placeholder={f.nullable ? "None" : undefined}
                onChange={(e) => set(f.name, e.target.value)}
              />
            )}
            {f.prop.description && (
              <p id={hintId} className="text-xs leading-snug text-muted">
                {f.prop.description}
              </p>
            )}
          </div>
        );
      })}
    </div>
  );
}
