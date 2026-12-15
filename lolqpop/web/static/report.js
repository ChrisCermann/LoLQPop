// "Problem melden": the PC builds a report (description + log without secrets),
// the phone shares it as a file or opens a prefilled GitHub issue.
window.reportUI = (() => {
  let report = null; // {name, text, issue_url} of the last report

  function open() {
    app.reportOpen = true;
    app.pushOpen = app.favsOpen = app.runesOpen = false;
    window.scrollTo(0, 0);
    render();
  }

  function close() {
    app.reportOpen = false;
    render();
  }

  async function create() {
    const text = $("report-text").value.trim();
    if (!text) {
      toast("Beschreib kurz, was passiert ist.");
      $("report-text").focus();
      return;
    }
    const btn = $("btn-report-create");
    btn.disabled = true;
    const result = await send("report", "create", { text, device: navigator.userAgent });
    btn.disabled = false;
    if (!result.ok || !result.data) return;
    report = result.data;
    $("report-name").textContent = report.name;
    $("report-preview").textContent = report.text;
    $("report-done").classList.remove("hidden");
    $("btn-report-share").textContent = canShareFile() ? "Teilen" : "Herunterladen";
    $("report-done").scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function reportFile() {
    return new File([report.text], report.name, { type: "text/plain" });
  }

  function canShareFile() {
    try {
      return !!(navigator.canShare && report && navigator.canShare({ files: [reportFile()] }));
    } catch (e) {
      return false;
    }
  }

  async function share() {
    if (!report) return;
    if (canShareFile()) {
      try {
        // own tap = fresh user gesture, which iOS needs for the share sheet
        await navigator.share({ files: [reportFile()], title: "LoLQPop-Problembericht" });
        return;
      } catch (e) {
        if (e && e.name === "AbortError") return; // closed the share sheet
      }
    }
    download();
  }

  function download() {
    const url = URL.createObjectURL(new Blob([report.text], { type: "text/plain" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = report.name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
  }

  for (const btn of document.querySelectorAll(".open-report")) btn.addEventListener("click", open);
  $("btn-report-back").addEventListener("click", close);
  $("btn-report-create").addEventListener("click", create);
  $("btn-report-share").addEventListener("click", share);
  $("btn-report-issue").addEventListener("click", () => {
    if (report) window.open(report.issue_url, "_blank", "noopener");
  });

  return { open };
})();
