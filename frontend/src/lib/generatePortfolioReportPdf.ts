import html2canvas from "html2canvas";
import { jsPDF } from "jspdf";

const REPORT_ROOT_ID = "portfolio-report-print-root";

/**
 * Rasterizes the Report panel DOM into a multi-page A4 PDF (visual match to on-screen dark cards).
 * Requires the Portfolio → Report tab to be active so `#portfolio-report-print-root` exists.
 */
export async function downloadPortfolioReportPdfFromDom(
  filename?: string
): Promise<void> {
  const el = document.getElementById(REPORT_ROOT_ID);
  if (!el) {
    throw new Error(
      "Report panel not found. Open Portfolio → Report and pick a section first."
    );
  }

  const canvas = await html2canvas(el, {
    scale: 2,
    useCORS: true,
    logging: false,
    backgroundColor: "#0a0d16",
    scrollX: 0,
    scrollY: -window.scrollY,
    windowWidth: el.scrollWidth,
    windowHeight: el.scrollHeight,
  });

  const imgData = canvas.toDataURL("image/png");
  const pdf = new jsPDF({
    orientation: "portrait",
    unit: "mm",
    format: "a4",
  });

  const pageWidth = pdf.internal.pageSize.getWidth();
  const pageHeight = pdf.internal.pageSize.getHeight();
  const margin = 10;
  const usable = pageHeight - margin * 2;
  const imgProps = pdf.getImageProperties(imgData);
  const imgW = pageWidth - margin * 2;
  const imgH = (imgProps.height * imgW) / imgProps.width;

  let heightLeft = imgH;
  let y = margin;

  pdf.addImage(imgData, "PNG", margin, y, imgW, imgH);
  heightLeft -= usable;

  while (heightLeft > 0) {
    y = margin - (imgH - heightLeft);
    pdf.addPage();
    pdf.addImage(imgData, "PNG", margin, y, imgW, imgH);
    heightLeft -= usable;
  }

  const name =
    filename ??
    `alphaneuron-report-screenshot-${new Date().toISOString().slice(0, 10)}.pdf`;
  pdf.save(name);
}
