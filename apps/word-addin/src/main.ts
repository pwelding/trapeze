import { convertDocx, fetchHealth } from "./api";
import { readDocumentBytes, type DocumentLike } from "./officeFile";
import { findElements, startPanel } from "./panel";
import "./taskpane.css";

Office.onReady((info) => {
  const el = findElements(document);
  if (info.host !== Office.HostType.Word) {
    el.status.textContent = "Open this panel from Microsoft Word.";
    return;
  }
  if (!Office.context.requirements.isSetSupported("File", "1.1")) {
    el.status.textContent = "This version of Word cannot share the document with add-ins.";
    return;
  }
  const doc = Office.context.document as unknown as DocumentLike;
  void startPanel(el, {
    health: () => fetchHealth(),
    documentUrl: () => Office.context.document.url ?? "",
    readDocument: (max) => readDocumentBytes(doc, max),
    convert: (bytes, name) => convertDocx(bytes, name),
  });
});
