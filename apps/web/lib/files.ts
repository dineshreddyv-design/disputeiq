import type { DisputeFormRules } from "@/lib/api";
import { formatBytes } from "@/lib/format";

/** Shared by the dispute form and the reply box. The server checks again (by the file's bytes). */
export const TYPE_LABEL: Record<string, string> = {
  "application/pdf": "PDF",
  "image/png": "PNG",
  "image/jpeg": "JPEG",
};
export const TYPE_EXTENSIONS: Record<string, string[]> = {
  "application/pdf": [".pdf"],
  "image/png": [".png"],
  "image/jpeg": [".jpg", ".jpeg"],
};

export function checkFile(file: File, rules: DisputeFormRules["attachments"]): string | null {
  const name = file.name.toLowerCase();
  const typeOk = rules.allowed_types.some(
    (t) => file.type === t || (TYPE_EXTENSIONS[t] ?? []).some((ext) => name.endsWith(ext)),
  );
  if (!typeOk) {
    return `Use a ${rules.allowed_types.map((t) => TYPE_LABEL[t] ?? t).join(", ")} file`;
  }
  if (file.size === 0) return "This file is empty";
  if (file.size > rules.max_bytes_per_file) {
    return `Larger than ${formatBytes(rules.max_bytes_per_file)}`;
  }
  return null;
}

export function toBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",", 2)[1] ?? "");
    reader.onerror = () => reject(new Error(`Could not read ${file.name}`));
    reader.readAsDataURL(file);
  });
}

/** The value for an <input type="file" accept=...> from the allowed types. */
export function acceptAttr(rules: DisputeFormRules["attachments"]): string {
  return rules.allowed_types.flatMap((t) => [t, ...(TYPE_EXTENSIONS[t] ?? [])]).join(",");
}

export function allowedTypesText(rules: DisputeFormRules["attachments"]): string {
  return rules.allowed_types.map((t) => TYPE_LABEL[t] ?? t).join(", ");
}
