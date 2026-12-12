export const MAX_BYTES = 50 * 1024 * 1024;

export const ALLOWED_EXTENSIONS = ["pdf", "docx", "txt", "md", "mp4", "mov", "webm", "mp3"] as const;

export const ACCEPT_ATTR = ALLOWED_EXTENSIONS.map((e) => `.${e}`).join(",");

/** Returns an error message, or null when the file may be uploaded. Mirrors the API's checks. */
export function validateFile(file: { name: string; size: number }): string | null {
  const ext = file.name.includes(".") ? file.name.split(".").pop()!.toLowerCase() : "";
  if (!(ALLOWED_EXTENSIONS as readonly string[]).includes(ext)) {
    return "Unsupported type. Use PDF, DOCX, TXT, MD, MP4, MOV, WEBM or MP3.";
  }
  if (file.size === 0) return "This file is empty.";
  if (file.size > MAX_BYTES) return "Too large: files can be at most 50 MB.";
  return null;
}
