const textFile = /\.(?:txt|md|markdown|csv|tsv|json|jsonl|log|yaml|yml|toml|xml|html|css|js|ts|jsx|tsx|py|sql)$/i;
const documentFile = /\.(pdf|docx|xlsx|pptx)$/i;
const maxDocumentBytes = 10 * 1024 * 1024;
const maxBytes = 256 * 1024;
const maxCharacters = 24000;

export function installFiles({ onChange, onFile }) {
  const picker = document.getElementById("files-folder");
  const upload = document.getElementById("files-upload");
  const browse = document.getElementById("browse-folder");
  const name = document.getElementById("composer-folder-name");
  const folderLabel = document.getElementById("add-folder-label");
  const remove = document.getElementById("remove-folder");
  let entries = [];
  let folder = "";

  function render() {
    remove.hidden = !folder;
    browse.hidden = !folder;
    browse.title = folder ? `Browse ${folder}` : "";
    name.textContent = folder;
    folderLabel.textContent = folder ? "Change folder" : "Add folder";
  }

  function choose() {
    picker.click();
  }

  function clear() {
    folder = "";
    entries = [];
    picker.value = "";
    render();
    onChange(false);
  }

  upload.addEventListener("change", () => {
    const file = upload.files[0];
    upload.value = "";
    if (file) onFile({ title: file.name, file });
  });
  picker.addEventListener("change", () => {
    const chosen = Array.from(picker.files);
    picker.value = "";
    if (!chosen.length) return;
    folder = chosen[0].webkitRelativePath.split("/")[0];
    entries = chosen.flatMap((file) => {
      const title = file.webkitRelativePath.split("/").slice(1).join("/");
      return title && title.length <= 1024 && (textFile.test(title) || documentFile.test(title)) ? [{ title, file }] : [];
    }).sort((left, right) => left.title.localeCompare(right.title));
    render();
    onChange(true);
  });

  function find(query) {
    const term = query.trim().toLowerCase();
    return entries.filter(({ title }) => title.toLowerCase().includes(term)).slice(0, 30);
  }

  async function read({ title, file }) {
    const extension = documentFile.exec(title)?.[1].toLowerCase();
    if (extension) {
      if (file.size > maxDocumentBytes) throw new Error("Document previews support files up to 10 MB.");
      const response = await fetch(`/api/files/preview/${extension}`, { method: "POST", body: file });
      const result = await response.json();
      if (!response.ok) throw new Error(result.detail || "Could not preview this document.");
      return { title, ...result };
    }
    if (!textFile.test(title)) throw new Error("Choose a PDF, Word, Excel, PowerPoint, or text file.");
    if (file.size > maxBytes) throw new Error("This file exceeds 256 KB. Save a smaller excerpt and choose the folder again.");
    let content;
    try {
      const bytes = await file.arrayBuffer();
      const bom = new Uint8Array(bytes, 0, Math.min(2, bytes.byteLength));
      const utf16 = bom[0] === 0xff && bom[1] === 0xfe ? "utf-16le" : bom[0] === 0xfe && bom[1] === 0xff ? "utf-16be" : null;
      content = new TextDecoder(utf16 ?? "utf-8", { fatal: true }).decode(bytes);
    } catch {
      throw new Error("Could not read the file as text. If it changed, choose the folder again.");
    }
    if (!content.trim() || content.includes("\0")) throw new Error("This file contains no supported text.");
    const characters = Array.from(content);
    return { title, content: characters.slice(0, maxCharacters).join(""), truncated: characters.length > maxCharacters };
  }

  return {
    choose, clear, find, read,
    upload: () => upload.click(),
    hasFolder: () => Boolean(folder),
  };
}
