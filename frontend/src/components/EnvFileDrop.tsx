import { FileText } from "lucide-react";
import { type DragEvent, useRef, useState } from "react";
import { parseDotenv } from "../lib/dotenv";

/** Pick or drop `.env` files (any file name); their variables are merged into `env`. */
export function EnvFileDrop({
  env,
  onChange,
}: {
  env: Record<string, string>;
  onChange: (env: Record<string, string>) => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const [note, setNote] = useState("");

  const load = async (files: FileList | File[]) => {
    const merged = { ...env };
    let count = 0;
    for (const file of Array.from(files)) {
      const vars = parseDotenv(await file.text());
      count += Object.keys(vars).length;
      Object.assign(merged, vars);
    }
    onChange(merged);
    setNote(`Added ${count} variable${count === 1 ? "" : "s"} from ${files.length} file(s)`);
  };

  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setOver(false);
    void load(e.dataTransfer.files);
  };

  return (
    // biome-ignore lint/a11y/useSemanticElements: a drop target that also opens the file picker
    <div
      className={`env-drop${over ? " over" : ""}`}
      role="button"
      tabIndex={0}
      onClick={() => input.current?.click()}
      onKeyDown={(e) => e.key === "Enter" && input.current?.click()}
      onDragOver={(e) => {
        e.preventDefault();
        setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={onDrop}
    >
      <FileText size={16} aria-hidden />
      <span>{note || "Drop .env files here or click to browse (any file name)"}</span>
      <input
        ref={input}
        type="file"
        multiple
        hidden
        data-testid="env-file-input"
        onClick={(e) => e.stopPropagation()}
        onChange={(e) => {
          if (e.target.files) void load(e.target.files);
          e.target.value = "";
        }}
      />
    </div>
  );
}
