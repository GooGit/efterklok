(() => {
  "use strict";

  const i18n = window.EfterklokI18n;
  const t = (key, vars) => i18n.t(key, vars);
  const statusLabel = (s) => i18n.statusLabel(s);
  const activityLabel = (a) => i18n.activityLabel(a);
  const intensityLabel = (v) => i18n.intensityLabel(v);
  const speedLabel = (sp) => i18n.speedLabel(sp);
  const unitIns = () => i18n.unitInsulin();
  const localeTag = () => i18n.localeTag();

  const state = {
    imageItems: [], // [{ blob, previewUrl }], max 3
    exifDate: null,
    mealLocation: null, // { lat, lon, source: "exif" | "geo" }
    mealLocationDismissed: false,
    mealNearbyMeals: [],
    mealNearbyLookupSeq: 0,
    mealTimeMode: "offset",
    mealOffsetMin: 0,
    mealActivityType: "none",
    mealActivityOffsetMin: 120,
    lastMealId: null,
    lastMealEatenAt: null,
    lastMealData: null,
    insulinPrebolusMin: 0,
    insulinSent: false,
    insulinSending: false,
    insulinAutoTimer: null,
    insulinSendPromise: null,
    pendingBolus: null,
    chatHistory: [],
    chatUpdatedAt: null,
    chatContextExcluded: false,
    chatPendingImages: [], // [{ blob, previewUrl, base64, mimeType }], max 2 (temporära)
    chatSentImages: [], // [{ blob, previewUrl }], bilder som skickats i nuvarande chatt

    actType: "gym",
    actStartOffset: 0,
    actDurationMin: 60,
    actIntensity: "moderate",

    corrTimeMode: "offset",
    corrOffsetMin: 0,

    historyFilter: "all",
    historyTimeOfDay: "all",
    historySearch: "",
    historyNearbyCoords: null, // { lat, lon, label, at, isCurrentLocation }
    compareMealIds: [],
    compareMealsById: new Map(),
    compareMode: "abs",
    latestInsights: null,
    insightsLoadedOnce: false,
    liveBgTimer: null,
  };

  // --- Helpers ---
  const $ = (id) => document.getElementById(id);

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function showToast(msg) {
    const el = $("toast");
    el.textContent = msg;
    el.classList.remove("hidden");
    clearTimeout(showToast._timer);
    showToast._timer = setTimeout(() => el.classList.add("hidden"), 3200);
  }

  function formatLocalTime(isoStr) {
    const d = new Date(isoStr);
    return d.toLocaleString(localeTag(), {
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  }

  function toDatetimeLocalValue(date) {
    const pad = (n) => String(n).padStart(2, "0");
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
  }

  async function apiFetch(url, options = {}) {
    const headers = new Headers(options.headers || {});
    headers.set("X-Efterklok-Locale", i18n.getLang());
    const resp = await fetch(url, { credentials: "same-origin", ...options, headers });
    if (resp.status === 401) {
      showLogin();
      throw new Error(t("common.not_logged_in"));
    }
    if (!resp.ok) {
      let detail = `HTTP ${resp.status}`;
      try {
        const j = await resp.json();
        if (j.detail) detail = j.detail;
      } catch (_) {}
      throw new Error(detail);
    }
    if (resp.status === 204) return null;
    return resp.json();
  }

  function syncQuickInsulinLabels() {
    const u = unitIns();
    document.querySelectorAll('.corr-quick-btn[data-kind="insulin"]').forEach((btn) => {
      btn.textContent = `+${btn.dataset.amount} ${u}`;
    });
  }

  function refreshLocalizedUI() {
    i18n.applyTranslations(document);
    syncQuickInsulinLabels();
    renderPendingBolusBanner(state.pendingBolus);
    renderChatContextBanner();
    renderPreviewGrid();
    renderMealLocationBar();
    updateInsulinTimePreview();
    if ($("meal-form-section")) {
      const locked = $("meal-form-section").classList.contains("is-locked");
      $("btn-analyze").textContent = locked ? t("meal.saved_btn") : t("meal.analyze_save");
    }
    if ($("btn-send-insulin")) {
      $("btn-send-insulin").textContent = state.insulinSent ? t("meal.sent_btn") : t("meal.send_now");
    }
    if ($("btn-meal-done")) {
      $("btn-meal-done").textContent = state.insulinSent ? t("meal.done_ok_btn") : t("meal.done_btn");
    }
    if (state.latestInsights && !$("insights-panel").classList.contains("hidden")) {
      renderInsightsPanel(state.latestInsights, { expanded: true });
    } else if (state.latestInsights) {
      $("insights-meta-hint").textContent = t("hist.insights_cached_hint", {
        time: formatLocalTime(state.latestInsights.generated_at),
        n: state.latestInsights.meals_analyzed,
      });
    }
    renderComparePanel();
    renderHistoryPlaceBanner();
    if (!$("app-shell").classList.contains("hidden")) {
      loadLiveBg();
      if ($("tab-history").classList.contains("active")) loadHistory();
      if ($("tab-activity").classList.contains("active")) {
        loadActivities();
        loadHealthSummary();
      }
      if ($("tab-correction").classList.contains("active")) loadCorrections();
    }
  }

  ["btn-lang-toggle", "btn-login-lang"].forEach((id) => {
    const btn = $(id);
    if (btn) {
      btn.addEventListener("click", () => {
        i18n.toggleLang();
        refreshLocalizedUI();
      });
    }
  });

  // --- Auth ---
  function showLogin() {
    $("login-screen").classList.remove("hidden");
    $("app-shell").classList.add("hidden");
    if (state.liveBgTimer) {
      clearInterval(state.liveBgTimer);
      state.liveBgTimer = null;
    }
  }

  function showApp() {
    $("login-screen").classList.add("hidden");
    $("app-shell").classList.remove("hidden");
    restoreChatContextFromStorage();
    renderChatContextBanner();
    loadLiveBg();
    if (!state.liveBgTimer) {
      state.liveBgTimer = setInterval(() => {
        if (document.visibilityState === "visible") loadLiveBg();
      }, 60000);
    }
    loadPendingBolus();
    loadActivities();
    loadHealthSummary();
  }

  async function loadLiveBg() {
    const pill = $("live-bg-pill");
    if (!pill) return;
    try {
      const d = await apiFetch("/api/nightscout/current");
      if (!d || !d.configured || d.mmol == null) {
        pill.classList.add("hidden");
        return;
      }
      const arrow = d.arrow ? ` ${escapeHtml(d.arrow)}` : "";
      const ageTxt = d.age_min != null ? `${d.age_min}m` : "";
      const stalePrefix = d.stale ? "⚠️ " : "";
      const iobHtml = d.iob_u != null && d.iob_u > 0
        ? `<span class="live-bg-iob">· ${d.iob_u}${unitIns()}</span>`
        : "";
      pill.innerHTML = `${stalePrefix}<span>${Number(d.mmol).toFixed(1)}${arrow}</span><span class="live-bg-age">${ageTxt}</span>${iobHtml}`;

      let cls = "live-bg-pill";
      if (d.stale) cls += " live-bg-stale";
      else if (d.mmol < (d.target_low ?? 4.0)) cls += " live-bg-low";
      else if (d.mmol > (d.target_high ?? 10.0)) cls += " live-bg-high";
      else cls += " live-bg-ok";
      pill.className = cls;
      pill.title = d.stale
        ? t("topbar.stale_bg_title", { age: d.age_min })
        : t("topbar.live_bg_tooltip", {
            mmol: d.mmol,
            age: d.age_min,
            iob: d.iob_u ?? 0,
            cob: d.cob_g ?? 0,
          });
    } catch (_) {}
  }

  $("live-bg-pill").addEventListener("click", () => {
    loadLiveBg();
    showToast(t("topbar.refreshing_bg"));
  });

  function renderPendingBolusBanner(pb) {
    state.pendingBolus = pb || null;
    const banner = $("pending-bolus-banner");
    const textEl = $("pending-bolus-text");
    if (!pb) {
      banner.classList.add("hidden");
      textEl.textContent = "";
      return;
    }
    const hhmm = new Date(pb.given_at).toLocaleTimeString(localeTag(), { hour: "2-digit", minute: "2-digit" });
    const syncNote = pb.nightscout_synced ? "" : t("meal.pending_bolus_local");
    textEl.textContent = t("meal.pending_bolus", { u: pb.insulin_u, time: hhmm, sync: syncNote });
    banner.classList.remove("hidden");
  }

  async function loadPendingBolus() {
    try {
      const pb = await apiFetch("/api/boluses/pending");
      renderPendingBolusBanner(pb);
    } catch (_) {}
  }

  $("btn-dismiss-pending-bolus").addEventListener("click", async () => {
    if (!state.pendingBolus) return;
    const id = state.pendingBolus.id;
    try {
      await apiFetch(`/api/boluses/pending/${id}`, { method: "DELETE" });
      renderPendingBolusBanner(null);
      showToast(t("meal.pending_bolus_dismissed"));
    } catch (err) {
      showToast(t("common.error", { msg: err.message }));
    }
  });

  $("login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    $("login-error").classList.add("hidden");
    try {
      await apiFetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ pin: $("pin-input").value }),
      });
      $("pin-input").value = "";
      showApp();
    } catch (err) {
      $("login-error").textContent = err.message;
      $("login-error").classList.remove("hidden");
    }
  });

  $("btn-logout").addEventListener("click", async () => {
    await fetch("/api/auth/logout", { method: "POST", credentials: "same-origin" });
    showLogin();
  });

  // --- Navigation ---
  function switchTab(target) {
    flushPendingInsulin();
    document.querySelectorAll(".nav-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.tab === target);
    });
    document.querySelectorAll(".tab-panel").forEach((p) => {
      p.classList.toggle("active", p.id === target);
    });

    if (target === "tab-meal") {
      loadPendingBolus();
      renderChatContextBanner();
      loadLiveBg();
    }
    if (target === "tab-chat") {
      const box = $("chat-messages");
      if (box) box.scrollTop = box.scrollHeight;
    }
    if (target === "tab-history") {
      loadHistory();
      if (!state.insightsLoadedOnce) loadLatestInsights();
    }
    if (target === "tab-correction") loadCorrections();
    if (target === "tab-activity") {
      loadActivities();
      loadHealthSummary();
    }
  }

  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  // --- Chip group helper ---
  function bindChipGroup(containerId, onSelect) {
    const container = $(containerId);
    container.addEventListener("click", (e) => {
      const chip = e.target.closest(".chip");
      if (!chip) return;
      container.querySelectorAll(".chip").forEach((c) => c.classList.remove("active"));
      chip.classList.add("active");
      onSelect(chip);
    });
  }

  // --- EXIF DateTimeOriginal & GPSInfo Parser (JPEG) ---
  function extractExifMeta(buffer) {
    const result = { date: null, lat: null, lon: null };
    try {
      const view = new DataView(buffer);
      if (view.byteLength < 12 || view.getUint16(0, false) !== 0xffd8) return result;
      let offset = 2;
      while (offset + 4 <= view.byteLength) {
        const marker = view.getUint16(offset, false);
        offset += 2;
        if ((marker & 0xff00) !== 0xff00 || marker === 0xffda || marker === 0xffd9) {
          break;
        }
        if ((marker >= 0xffd0 && marker <= 0xffd7) || marker === 0xff01) {
          continue;
        }
        if (offset + 2 > view.byteLength) break;
        const segLen = view.getUint16(offset, false);
        if (segLen < 2 || offset + segLen > view.byteLength) break;

        if (
          marker === 0xffe1 &&
          segLen >= 16 &&
          view.getUint32(offset + 2, false) === 0x45786966 &&
          view.getUint16(offset + 6, false) === 0x0000
        ) {
          const tiffStart = offset + 8;
          const byteOrder = view.getUint16(tiffStart, false);
          if (byteOrder !== 0x4949 && byteOrder !== 0x4d4d) {
            offset += segLen;
            continue;
          }
          const little = byteOrder === 0x4949;
          const ifd0Offset = tiffStart + view.getUint32(tiffStart + 4, little);

          // 1. DateTimeOriginal (0x9003) / DateTimeDigitized (0x9004) i ExifIFD (0x8769)
          const exifIfdEntry = findTagEntry(view, ifd0Offset, little, 0x8769);
          if (exifIfdEntry) {
            const exifIfdOffset = tiffStart + view.getUint32(exifIfdEntry.valueFieldOffset, little);
            const rawDt =
              readExifAscii(view, exifIfdOffset, tiffStart, little, 0x9003) ||
              readExifAscii(view, exifIfdOffset, tiffStart, little, 0x9004);
            if (rawDt) {
              const m = rawDt.match(/^(\d{4}):(\d{2}):(\d{2}) (\d{2}):(\d{2}):(\d{2})/);
              if (m) {
                result.date = new Date(+m[1], +m[2] - 1, +m[3], +m[4], +m[5], +m[6]);
              }
            }
          }

          // 2. GPSInfo-IFD (0x8825)
          const gpsIfdEntry = findTagEntry(view, ifd0Offset, little, 0x8825);
          if (gpsIfdEntry) {
            const gpsIfdOffset = tiffStart + view.getUint32(gpsIfdEntry.valueFieldOffset, little);
            const latRef = readExifAscii(view, gpsIfdOffset, tiffStart, little, 0x0001);
            const latDms = readExifRationals(view, gpsIfdOffset, tiffStart, little, 0x0002, 3);
            const lonRef = readExifAscii(view, gpsIfdOffset, tiffStart, little, 0x0003);
            const lonDms = readExifRationals(view, gpsIfdOffset, tiffStart, little, 0x0004, 3);
            if (latDms && lonDms) {
              let lat = latDms[0] + latDms[1] / 60 + latDms[2] / 3600;
              let lon = lonDms[0] + lonDms[1] / 60 + lonDms[2] / 3600;
              if (latRef && latRef.toUpperCase().startsWith("S")) lat = -Math.abs(lat);
              if (lonRef && lonRef.toUpperCase().startsWith("W")) lon = -Math.abs(lon);
              const isValid =
                Number.isFinite(lat) &&
                Number.isFinite(lon) &&
                lat >= -90 &&
                lat <= 90 &&
                lon >= -180 &&
                lon <= 180 &&
                !(Math.abs(lat) < 1e-6 && Math.abs(lon) < 1e-6);
              if (isValid) {
                result.lat = Number(lat.toFixed(6));
                result.lon = Number(lon.toFixed(6));
              }
            }
          }
          break;
        }
        offset += segLen;
      }
    } catch (_) {
      return result;
    }
    return result;
  }

  function findTagEntry(view, dirStart, little, tagId) {
    if (dirStart < 0 || dirStart + 2 > view.byteLength) return null;
    const count = view.getUint16(dirStart, little);
    for (let i = 0; i < count; i++) {
      const entry = dirStart + 2 + i * 12;
      if (entry + 12 > view.byteLength) break;
      if (view.getUint16(entry, little) === tagId) {
        return {
          type: view.getUint16(entry + 2, little),
          count: view.getUint32(entry + 4, little),
          valueFieldOffset: entry + 8,
        };
      }
    }
    return null;
  }

  function readExifAscii(view, dirStart, tiffStart, little, tagId) {
    const entry = findTagEntry(view, dirStart, little, tagId);
    if (!entry || entry.type !== 2 || entry.count === 0) return null;
    const start =
      entry.count <= 4
        ? entry.valueFieldOffset
        : tiffStart + view.getUint32(entry.valueFieldOffset, little);
    if (start < 0 || start + entry.count > view.byteLength) return null;
    let out = "";
    for (let i = 0; i < entry.count; i++) {
      const ch = view.getUint8(start + i);
      if (ch === 0) break;
      out += String.fromCharCode(ch);
    }
    return out.trim() || null;
  }

  function readExifRationals(view, dirStart, tiffStart, little, tagId, expectedCount) {
    const entry = findTagEntry(view, dirStart, little, tagId);
    if (!entry || (entry.type !== 5 && entry.type !== 10) || entry.count < expectedCount) {
      return null;
    }
    const start = tiffStart + view.getUint32(entry.valueFieldOffset, little);
    if (start < 0 || start + expectedCount * 8 > view.byteLength) return null;
    const signed = entry.type === 10;
    const vals = [];
    for (let i = 0; i < expectedCount; i++) {
      const pos = start + i * 8;
      const num = signed ? view.getInt32(pos, little) : view.getUint32(pos, little);
      const den = signed ? view.getInt32(pos + 4, little) : view.getUint32(pos + 4, little);
      if (den === 0) return null;
      vals.push(num / den);
    }
    return vals;
  }

  // --- Geolocation helper (fallback när bild saknar EXIF GPS & för "📍 Härifrån") ---
  function requestCurrentPosition({ timeout = 6500, maximumAge = 90000 } = {}) {
    if (!navigator.geolocation) {
      return Promise.reject(new Error(t("geo.unsupported")));
    }
    const getPos = (opts) =>
      new Promise((resolve, reject) => {
        navigator.geolocation.getCurrentPosition(
          (pos) =>
            resolve({
              lat: Number(pos.coords.latitude.toFixed(6)),
              lon: Number(pos.coords.longitude.toFixed(6)),
            }),
          reject,
          opts
        );
      });

    return getPos({ enableHighAccuracy: true, timeout, maximumAge }).catch((err) => {
      if (err && err.code === 1) throw new Error(t("geo.denied"));
      return getPos({ enableHighAccuracy: false, timeout: 4000, maximumAge: 180000 });
    });
  }

  function renderMealLocationBar() {
    const emptyEl = $("meal-location-empty");
    const activeEl = $("meal-location-active");
    const statusEl = $("meal-location-status");
    const hintEl = $("meal-nearby-hint");
    if (!emptyEl || !activeEl) return;

    if (!state.mealLocation) {
      emptyEl.classList.remove("hidden");
      activeEl.classList.add("hidden");
      if (hintEl) {
        hintEl.classList.add("hidden");
        hintEl.textContent = "";
      }
      return;
    }

    emptyEl.classList.add("hidden");
    activeEl.classList.remove("hidden");
    const srcTxt = state.mealLocation.source === "exif" ? t("meal.location_exif") : t("meal.location_geo");
    const count = state.mealNearbyMeals.length;
    statusEl.textContent =
      count > 0
        ? t("meal.location_status_known", { src: srcTxt, count })
        : t("meal.location_status", { src: srcTxt });

    if (hintEl) {
      if (count > 0) {
        const latest = state.mealNearbyMeals[0];
        const badge = statusLabel(latest.eval_status);
        const insVal = latest.insulin_total_u ?? latest.logged_insulin_u;
        const insTxt = insVal != null ? `, ${insVal}${unitIns()}` : "";
        hintEl.textContent = t("meal.nearby_hint", { count, dish: latest.dish_name, badge, ins: insTxt });
        hintEl.classList.remove("hidden");
      } else {
        hintEl.classList.add("hidden");
        hintEl.textContent = "";
      }
    }
  }

  async function lookupNearbyPlaceForMeal(lat, lon) {
    const seq = ++state.mealNearbyLookupSeq;
    try {
      const params = new URLSearchParams({
        lat: String(lat),
        lon: String(lon),
        radius_m: "150",
        limit: "5",
      });
      const nearby = await apiFetch(`/api/meals?${params.toString()}`);
      if (seq !== state.mealNearbyLookupSeq || !state.mealLocation) return;
      state.mealNearbyMeals = nearby || [];
      const placeInput = $("meal-place-label");
      if (placeInput && !placeInput.value.trim()) {
        const existingLabel = state.mealNearbyMeals.find((m) => m.place_label)?.place_label;
        if (existingLabel) {
          placeInput.value = existingLabel;
        }
      }
      renderMealLocationBar();
    } catch (_) {}
  }

  function setMealLocation(lat, lon, source) {
    state.mealLocation = { lat, lon, source };
    state.mealLocationDismissed = false;
    state.mealNearbyMeals = [];
    renderMealLocationBar();
    lookupNearbyPlaceForMeal(lat, lon);
  }

  async function tryGeolocationFallbackForMeal() {
    if (state.mealLocation || state.mealLocationDismissed) return;
    if (state.exifDate && Math.abs(Date.now() - state.exifDate.getTime()) > 30 * 60 * 1000) {
      return; // Tagga inte gamla galleribilder automatiskt med nuvarande position
    }
    try {
      const pos = await requestCurrentPosition({ timeout: 5500, maximumAge: 120000 });
      if (!state.mealLocation && !state.mealLocationDismissed && state.imageItems.length > 0) {
        setMealLocation(pos.lat, pos.lon, "geo");
      }
    } catch (_) {
      // Tyst fallback – ska aldrig störa flödet vid matbordet
    }
  }

  // --- Client-side Canvas Resize (max 1024px WebP) ---
  async function resizeImageToBlob(file, maxDim = 1024) {
    const bitmap = await createImageBitmap(file, { imageOrientation: "from-image" });
    let { width, height } = bitmap;
    if (width > maxDim || height > maxDim) {
      const scale = Math.min(maxDim / width, maxDim / height);
      width = Math.round(width * scale);
      height = Math.round(height * scale);
    }
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext("2d");
    ctx.drawImage(bitmap, 0, 0, width, height);
    bitmap.close();

    return new Promise((resolve) => {
      canvas.toBlob(
        (blob) => {
          if (blob) resolve(blob);
          else canvas.toBlob((jpg) => resolve(jpg), "image/jpeg", 0.85);
        },
        "image/webp",
        0.82
      );
    });
  }

  const MAX_MEAL_PHOTOS = 3;

  function renderPreviewGrid() {
    const container = $("preview-container");
    const grid = $("preview-grid");
    const countEl = $("preview-count");
    if (!state.imageItems.length) {
      container.classList.add("hidden");
      grid.innerHTML = "";
      $("btn-analyze").disabled = true;
      return;
    }

    container.classList.remove("hidden");
    grid.innerHTML = state.imageItems
      .map(
        (item, idx) => `<div class="preview-thumb-card">
          <img src="${item.previewUrl}" alt="Meal photo ${idx + 1}">
          <button type="button" class="clear-photo-btn" data-remove-photo="${idx}" title="${escapeHtml(t("meal.remove_photo"))}">✕</button>
        </div>`
      )
      .join("");

    grid.querySelectorAll("[data-remove-photo]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const idx = Number(btn.dataset.removePhoto);
        const removed = state.imageItems.splice(idx, 1);
        if (removed[0]) URL.revokeObjectURL(removed[0].previewUrl);
        if (!state.imageItems.length) {
          state.exifDate = null;
          $("chip-exif-time").classList.add("hidden");
          if (state.mealLocation && state.mealLocation.source === "exif") {
            state.mealLocation = null;
            state.mealNearbyMeals = [];
            state.mealNearbyLookupSeq++;
            renderMealLocationBar();
          }
        }
        renderPreviewGrid();
      });
    });

    const left = MAX_MEAL_PHOTOS - state.imageItems.length;
    countEl.textContent = left > 0
      ? t("meal.photo_count_more", { count: state.imageItems.length, max: MAX_MEAL_PHOTOS, left })
      : t("meal.photo_count_full", { max: MAX_MEAL_PHOTOS });
    $("btn-analyze").disabled = false;
  }

  async function handleFilesSelected(fileList) {
    const files = Array.from(fileList || []);
    if (!files.length) return;

    for (const file of files) {
      if (state.imageItems.length >= MAX_MEAL_PHOTOS) {
        showToast(t("meal.max_photos", { max: MAX_MEAL_PHOTOS }));
        break;
      }
      if (!state.exifDate || (!state.mealLocation && !state.mealLocationDismissed)) {
        const buf = await file.slice(0, 262144).arrayBuffer();
        const exif = extractExifMeta(buf);
        if (!state.exifDate && exif.date && Math.abs(Date.now() - exif.date.getTime()) < 7 * 86400 * 1000) {
          state.exifDate = exif.date;
          const exifChip = $("chip-exif-time");
          const hhmm = exif.date.toLocaleTimeString(localeTag(), { hour: "2-digit", minute: "2-digit" });
          exifChip.textContent = `📸 ${hhmm}`;
          exifChip.classList.remove("hidden");
          $("meal-time-chips").querySelectorAll(".chip").forEach((c) => c.classList.remove("active"));
          exifChip.classList.add("active");
          state.mealTimeMode = "exif";
          $("meal-custom-time").classList.add("hidden");
        }
        if (!state.mealLocation && !state.mealLocationDismissed && exif.lat != null && exif.lon != null) {
          setMealLocation(exif.lat, exif.lon, "exif");
        }
      }
      const resizedBlob = await resizeImageToBlob(file, 1024);
      state.imageItems.push({ blob: resizedBlob, previewUrl: URL.createObjectURL(resizedBlob) });
    }
    renderPreviewGrid();
    if (state.imageItems.length > 0 && !state.mealLocation && !state.mealLocationDismissed) {
      tryGeolocationFallbackForMeal();
    }
  }

  $("btn-meal-locate").addEventListener("click", async () => {
    const btn = $("btn-meal-locate");
    btn.disabled = true;
    btn.textContent = t("meal.locating");
    try {
      const pos = await requestCurrentPosition();
      setMealLocation(pos.lat, pos.lon, "geo");
      showToast(t("meal.location_fetched"));
    } catch (err) {
      showToast(t("meal.location_failed", { msg: err.message || t("meal.location_check_perm") }));
    } finally {
      btn.disabled = false;
      btn.textContent = t("meal.add_location");
    }
  });

  $("btn-clear-meal-location").addEventListener("click", () => {
    state.mealLocation = null;
    state.mealLocationDismissed = true;
    state.mealNearbyMeals = [];
    state.mealNearbyLookupSeq++;
    const placeInput = $("meal-place-label");
    if (placeInput) placeInput.value = "";
    renderMealLocationBar();
  });

  $("camera-input").addEventListener("change", async (e) => {
    await handleFilesSelected(e.target.files);
    e.target.value = "";
  });
  $("gallery-input").addEventListener("change", async (e) => {
    await handleFilesSelected(e.target.files);
    e.target.value = "";
  });

  function setMealFormLocked(locked) {
    const section = $("meal-form-section");
    section.classList.toggle("is-locked", locked);
    $("camera-input").disabled = locked;
    $("gallery-input").disabled = locked;
    $("meal-note").disabled = locked;
    if ($("meal-place-label")) $("meal-place-label").disabled = locked;
    $("meal-custom-time").disabled = locked;
    $("btn-analyze").disabled = locked || !state.imageItems.length;
    $("btn-analyze").textContent = locked ? t("meal.saved_btn") : t("meal.analyze_save");
  }

  function setInsulinLocked(locked) {
    $("insulin-units-input").disabled = locked;
    $("btn-send-insulin").disabled = locked;
    $("insulin-timing-chips").classList.toggle("is-locked", locked);
    $("btn-send-insulin").textContent = locked ? t("meal.sent_btn") : t("meal.send_now");
  }

  function resetMealForm() {
    clearTimeout(state.insulinAutoTimer);
    state.imageItems.forEach((item) => URL.revokeObjectURL(item.previewUrl));
    state.imageItems = [];
    state.exifDate = null;
    state.mealLocation = null;
    state.mealLocationDismissed = false;
    state.mealNearbyMeals = [];
    state.mealNearbyLookupSeq++;
    state.lastMealId = null;
    state.lastMealEatenAt = null;
    state.insulinSent = false;
    state.insulinSending = false;
    state.insulinSendPromise = null;
    state.mealTimeMode = "offset";
    state.mealOffsetMin = 0;
    state.mealActivityType = "none";

    $("camera-input").value = "";
    $("gallery-input").value = "";
    $("meal-note").value = "";
    if ($("meal-place-label")) $("meal-place-label").value = "";
    renderMealLocationBar();
    $("chip-exif-time").classList.add("hidden");
    $("meal-custom-time").classList.add("hidden");
    $("meal-time-chips").querySelectorAll(".chip").forEach((c) => {
      c.classList.toggle("active", c.dataset.mode === "offset" && c.dataset.min === "0");
    });
    $("meal-activity-chips").querySelectorAll(".chip").forEach((c) => {
      c.classList.toggle("active", c.dataset.type === "none");
    });
    $("meal-activity-offset-row").classList.add("hidden");

    renderPreviewGrid();
    setMealFormLocked(false);
    setInsulinLocked(false);
    $("insulin-units-input").value = "";
    $("insulin-status-msg").classList.add("hidden");
    $("insulin-status-msg").className = "muted small mt-8 hidden";
    $("btn-meal-done").className = "btn btn-secondary btn-full mt-12";
    $("btn-meal-done").textContent = t("meal.done_btn");
    $("meal-result-card").classList.add("hidden");
    loadPendingBolus();
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  bindChipGroup("meal-time-chips", (chip) => {
    state.mealTimeMode = chip.dataset.mode;
    if (state.mealTimeMode === "offset") {
      state.mealOffsetMin = Number(chip.dataset.min);
      $("meal-custom-time").classList.add("hidden");
    } else if (state.mealTimeMode === "custom") {
      $("meal-custom-time").value = toDatetimeLocalValue(new Date());
      $("meal-custom-time").classList.remove("hidden");
    } else {
      $("meal-custom-time").classList.add("hidden");
    }
  });

  bindChipGroup("meal-activity-chips", (chip) => {
    state.mealActivityType = chip.dataset.type;
    $("meal-activity-offset-row").classList.toggle("hidden", state.mealActivityType === "none");
  });

  bindChipGroup("meal-offset-chips", (chip) => {
    state.mealActivityOffsetMin = Number(chip.dataset.offset);
  });

  function computeMealEatenAt() {
    if (state.mealTimeMode === "exif" && state.exifDate) {
      return state.exifDate.toISOString();
    }
    if (state.mealTimeMode === "custom" && $("meal-custom-time").value) {
      return new Date($("meal-custom-time").value).toISOString();
    }
    const d = new Date(Date.now() + (state.mealOffsetMin || 0) * 60000);
    return d.toISOString();
  }

  // --- Analyze & Save Meal ---
  $("btn-analyze").addEventListener("click", async () => {
    if (!state.imageItems.length) return;
    const btn = $("btn-analyze");
    btn.disabled = true;
    btn.textContent = t("meal.analyzing");

    try {
      const fd = new FormData();
      state.imageItems.forEach((item, idx) => {
        fd.append("images", item.blob, `meal_${idx}.webp`);
      });
      fd.append("eaten_at", computeMealEatenAt());
      fd.append("user_note", $("meal-note").value.trim());
      if (state.mealLocation) {
        fd.append("lat", String(state.mealLocation.lat));
        fd.append("lon", String(state.mealLocation.lon));
      }
      const placeLabelVal = $("meal-place-label") ? $("meal-place-label").value.trim() : "";
      if (placeLabelVal) {
        fd.append("place_label", placeLabelVal);
      }
      const chatCtx = getFreshChatContextText();
      if (chatCtx) {
        fd.append("chat_context", chatCtx);
      }
      fd.append("activity_type", state.mealActivityType);
      if (state.mealActivityType !== "none") {
        fd.append("activity_offset_min", String(state.mealActivityOffsetMin));
      }

      const data = await apiFetch("/api/meals", { method: "POST", body: fd });
      setMealFormLocked(true);
      renderMealResult(data);
      showToast(t("meal.saved_toast"));
    } catch (err) {
      btn.disabled = false;
      btn.textContent = t("meal.analyze_save");
      showToast(t("common.error", { msg: err.message }));
    }
  });

  function renderMealResult(m) {
    clearTimeout(state.insulinAutoTimer);
    state.lastMealId = m.id;
    state.lastMealEatenAt = new Date(m.eaten_at);
    state.lastMealData = m;
    state.insulinPrebolusMin = 0;
    state.insulinSent = false;
    state.insulinSending = false;
    state.insulinSendPromise = null;
    $("insulin-timing-chips").querySelectorAll(".chip").forEach((c) => {
      c.classList.toggle("active", c.dataset.prebolus === "0");
    });
    updateInsulinTimePreview();

    $("res-dish-name").textContent = m.dish_name;
    $("res-speed-badge").textContent = speedLabel(m.macros.absorption_speed);
    $("res-speed-badge").className = "badge badge-pending";

    const resPlaceEl = $("res-place-badge");
    if (resPlaceEl) {
      if (m.place_label) {
        resPlaceEl.textContent = `📍 ${m.place_label}`;
        resPlaceEl.classList.remove("hidden");
      } else if (m.lat != null && m.lon != null) {
        resPlaceEl.textContent = t("meal.gps_saved");
        resPlaceEl.classList.remove("hidden");
      } else {
        resPlaceEl.textContent = "";
        resPlaceEl.classList.add("hidden");
      }
    }

    $("res-carbs").textContent = `${m.macros.carbs_g}g`;
    $("res-fat").textContent = `${m.macros.fat_g}g`;
    $("res-protein").textContent = `${m.macros.protein_g}g`;

    const fpuVal = m.macros.fpu != null
      ? Number(m.macros.fpu)
      : Number(((m.macros.fat_g * 9 + m.macros.protein_g * 4) / 100).toFixed(1));
    const fpuEl = $("res-fpu-banner");
    if (fpuVal > 0) {
      fpuEl.classList.remove("hidden");
      if (fpuVal >= 2.0) {
        fpuEl.className = "fpu-banner fpu-warn";
        fpuEl.textContent = t("meal.fpu_warn", { fpu: fpuVal.toFixed(1) });
      } else {
        fpuEl.className = "fpu-banner";
        fpuEl.textContent = t("meal.fpu_low", { fpu: fpuVal.toFixed(1) });
      }
    } else {
      fpuEl.classList.add("hidden");
    }

    const compEl = $("res-components-list");
    if (m.components && m.components.length > 0) {
      compEl.innerHTML = m.components
        .map((c) => {
          const fp = (c.fat_g || c.protein_g) ? ` (${c.fat_g}${t("common.fat_short")}/${c.protein_g}${t("common.protein_short")})` : "";
          return `<span class="component-chip" title="${escapeHtml(c.name)}: ${c.carbs_g}g ${t("common.carbs_short")}${fp}">${escapeHtml(c.name)} <strong>${c.carbs_g}g</strong></span>`;
        })
        .join("");
      compEl.classList.remove("hidden");
    } else {
      compEl.innerHTML = "";
      compEl.classList.add("hidden");
    }

    $("res-advice").textContent = m.initial_advice || t("meal.advice_empty");

    const simContainer = $("res-similar-list");
    if (m.similar_past_meals && m.similar_past_meals.length > 0) {
      const refs = m.similar_past_meals;
      const curvesCount = refs.filter((r) => r.curve_data && r.curve_data.cgm && r.curve_data.cgm.length >= 2).length;
      const overlayHtml = curvesCount >= 2
        ? `<div class="chat-overlay-wrap mt-8">
             <button type="button" class="text-btn-muted sim-overlay-toggle">${t("meal.compare_similar")}</button>
             <div class="chat-overlay-box sim-overlay-box hidden">${renderOverlayCurvesSvg(refs)}</div>
           </div>`
        : "";
      simContainer.innerHTML = overlayHtml + refs
        .map((s) => {
          const badge = statusLabel(s.eval_status);
          const ins = s.insulin_total_u != null ? ` • 💉 ${s.insulin_total_u}${unitIns()}` : "";
          const placeTag = s.distance_m != null
            ? `<span class="same-place-tag">📍 ${escapeHtml(s.place_label || t("meal.same_place"))} (~${s.distance_m}m)</span>`
            : (s.place_label ? `<span class="same-place-tag">📍 ${escapeHtml(s.place_label)}</span>` : "");
          const svg = renderCurveSvg(s.curve_data, { compact: true });
          const curveHtml = svg ? `<div class="mt-8">${svg}</div>` : "";
          return `<div class="similar-item">
            <strong>${escapeHtml(s.dish_name)}</strong>${placeTag} (${formatLocalTime(s.eaten_at)} • ${badge}${ins})<br>
            <span class="muted">${escapeHtml(s.ai_lesson || "")}</span>
            ${curveHtml}
          </div>`;
        })
        .join("");
      const ovToggle = simContainer.querySelector(".sim-overlay-toggle");
      if (ovToggle) {
        ovToggle.addEventListener("click", () => {
          const box = simContainer.querySelector(".sim-overlay-box");
          if (!box) return;
          const hidden = box.classList.toggle("hidden");
          ovToggle.textContent = hidden ? t("meal.compare_similar") : t("meal.hide_overlay");
        });
      }
    } else {
      simContainer.innerHTML = "";
    }

    if (m.logged_insulin_u != null) {
      state.insulinSent = true;
      $("insulin-units-input").value = m.logged_insulin_u;
      const givenTime = m.logged_insulin_at
        ? new Date(m.logged_insulin_at).toLocaleTimeString(localeTag(), { hour: "2-digit", minute: "2-digit" })
        : "";
      const nsNote = m.ns_treatment_id ? t("meal.synced_to_ns_dot") : "";
      $("insulin-status-msg").textContent = t("meal.linked_prebolus", {
        u: m.logged_insulin_u,
        time: givenTime ? ` (${givenTime})` : "",
        ns: nsNote,
      });
      $("insulin-status-msg").className = "insulin-status-ok small mt-8";
      setInsulinLocked(true);
      $("btn-meal-done").className = "btn btn-primary btn-full mt-12";
      $("btn-meal-done").textContent = t("meal.done_ok_btn");
    } else {
      setInsulinLocked(false);
      $("insulin-units-input").value = "";
      $("insulin-status-msg").className = "muted small mt-8 hidden";
      $("btn-meal-done").className = "btn btn-secondary btn-full mt-12";
      $("btn-meal-done").textContent = t("meal.done_btn");
    }
    $("meal-result-card").classList.remove("hidden");
    $("meal-result-card").scrollIntoView({ behavior: "smooth", block: "nearest" });
    loadPendingBolus();
  }

  $("btn-meal-done").addEventListener("click", async () => {
    await flushPendingInsulin();
    resetMealForm();
  });

  function computeInsulinGivenAt() {
    if (state.insulinPrebolusMin === 0) {
      return new Date();
    }
    const base = state.lastMealEatenAt || new Date();
    return new Date(base.getTime() - state.insulinPrebolusMin * 60000);
  }

  function updateInsulinTimePreview() {
    const el = $("insulin-time-preview");
    if (!el) return;
    if (state.insulinPrebolusMin === 0) {
      el.textContent = t("meal.insulin_time_now");
      return;
    }
    const dt = computeInsulinGivenAt();
    const hhmm = dt.toLocaleTimeString(localeTag(), { hour: "2-digit", minute: "2-digit" });
    el.textContent = t("meal.insulin_time_pre", { time: hhmm, min: state.insulinPrebolusMin });
  }

  function scheduleAutoSendInsulin() {
    clearTimeout(state.insulinAutoTimer);
    if (!state.lastMealId || state.insulinSent || state.insulinSending) return;
    const units = parseFloat($("insulin-units-input").value);
    const msgEl = $("insulin-status-msg");
    if (!units || units <= 0) {
      msgEl.className = "muted small mt-8 hidden";
      return;
    }
    msgEl.textContent = t("meal.auto_send_hint", { u: units });
    msgEl.className = "muted small mt-8";
    state.insulinAutoTimer = setTimeout(() => {
      submitMealInsulin();
    }, 5000);
  }

  async function submitMealInsulin({ keepalive = false } = {}) {
    if (!state.lastMealId || state.insulinSent) return;
    if (state.insulinSending && state.insulinSendPromise) {
      return state.insulinSendPromise;
    }
    const units = parseFloat($("insulin-units-input").value);
    if (!units || units <= 0) return;

    clearTimeout(state.insulinAutoTimer);
    state.insulinSending = true;

    const btn = $("btn-send-insulin");
    btn.disabled = true;
    btn.textContent = t("meal.sending");

    const mealId = state.lastMealId;
    const givenAt = computeInsulinGivenAt();
    const payload = JSON.stringify({
      insulin_u: units,
      given_at: givenAt.toISOString(),
    });

    if (keepalive) {
      state.insulinSent = true;
      state.insulinSending = false;
      fetch(`/api/meals/${mealId}/insulin`, {
        method: "POST",
        credentials: "same-origin",
        keepalive: true,
        headers: {
          "Content-Type": "application/json",
          "X-Efterklok-Locale": i18n.getLang(),
        },
        body: payload,
      }).catch(() => {});
      const msgEl = $("insulin-status-msg");
      msgEl.textContent = t("meal.sent_keepalive", { u: units });
      msgEl.className = "insulin-status-ok small mt-8";
      setInsulinLocked(true);
      $("btn-meal-done").className = "btn btn-primary btn-full mt-12";
      $("btn-meal-done").textContent = t("meal.done_ok_btn");
      return;
    }

    const run = (async () => {
      try {
        const res = await apiFetch(`/api/meals/${mealId}/insulin`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: payload,
        });
        state.insulinSent = true;
        const msgEl = $("insulin-status-msg");
        msgEl.textContent = res.synced_to_nightscout
          ? t("meal.done_ready_ns", { msg: res.message })
          : t("meal.done_ready_local", { msg: res.message });
        msgEl.className = res.synced_to_nightscout ? "insulin-status-ok small mt-8" : "muted small mt-8";
        setInsulinLocked(true);
        $("btn-meal-done").className = "btn btn-primary btn-full mt-12";
        $("btn-meal-done").textContent = t("meal.done_ok_btn");
        showToast(res.synced_to_nightscout ? t("meal.sent_to_ns_toast") : t("meal.saved_local_toast"));
      } catch (err) {
        btn.disabled = false;
        btn.textContent = t("meal.send_now");
        showToast(t("common.error", { msg: err.message }));
      } finally {
        state.insulinSending = false;
        state.insulinSendPromise = null;
      }
    })();

    state.insulinSendPromise = run;
    return run;
  }

  function flushPendingInsulin({ keepalive = false } = {}) {
    if (state.insulinSending && state.insulinSendPromise) {
      return state.insulinSendPromise;
    }
    const units = parseFloat($("insulin-units-input").value);
    if (state.lastMealId && !state.insulinSent && units > 0) {
      return submitMealInsulin({ keepalive });
    }
    return Promise.resolve();
  }

  bindChipGroup("insulin-timing-chips", (chip) => {
    state.insulinPrebolusMin = Number(chip.dataset.prebolus);
    updateInsulinTimePreview();
    scheduleAutoSendInsulin();
  });

  $("insulin-units-input").addEventListener("input", scheduleAutoSendInsulin);
  $("insulin-units-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      submitMealInsulin();
    }
  });

  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") {
      flushPendingInsulin({ keepalive: true });
    }
  });
  window.addEventListener("pagehide", () => {
    flushPendingInsulin({ keepalive: true });
  });

  // --- Log Insulin to Nightscout (manual instant click) ---
  $("btn-send-insulin").addEventListener("click", () => {
    const units = parseFloat($("insulin-units-input").value);
    if (!units || units <= 0) {
      showToast(t("meal.invalid_dose"));
      return;
    }
    submitMealInsulin();
  });

  // --- Chat: Fråga Efterklok ---
  function appendChatBubble(role, htmlContent) {
    const box = $("chat-messages");
    box.classList.remove("hidden");
    const emptyHint = $("chat-empty-hint");
    if (emptyHint) emptyHint.classList.add("hidden");
    $("btn-chat-clear").classList.remove("hidden");
    const div = document.createElement("div");
    div.className = `chat-bubble ${role}`;
    div.innerHTML = htmlContent;
    box.appendChild(div);
    box.scrollTop = box.scrollHeight;
    return div;
  }

  function blobToBase64(blob) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => {
        const result = String(reader.result || "");
        const comma = result.indexOf(",");
        resolve(comma >= 0 ? result.slice(comma + 1) : result);
      };
      reader.onerror = () => reject(new Error("Could not read image data"));
      reader.readAsDataURL(blob);
    });
  }

  const MAX_CHAT_PHOTOS = 2;
  const CHAT_STORAGE_KEY = "efterklok_chat_ctx_v1";
  const CHAT_CONTEXT_TTL_MS = 90 * 60 * 1000;

  function saveChatContextToStorage() {
    try {
      if (!state.chatHistory.length) {
        localStorage.removeItem(CHAT_STORAGE_KEY);
        return;
      }
      localStorage.setItem(
        CHAT_STORAGE_KEY,
        JSON.stringify({
          history: state.chatHistory.slice(-8),
          updatedAt: state.chatUpdatedAt || Date.now(),
        })
      );
    } catch (_) {}
  }

  function restoreChatContextFromStorage() {
    if (state.chatHistory.length > 0) return;
    try {
      const raw = localStorage.getItem(CHAT_STORAGE_KEY);
      if (!raw) return;
      const parsed = JSON.parse(raw);
      if (!parsed || !Array.isArray(parsed.history) || !parsed.history.length) return;
      const updatedAt = Number(parsed.updatedAt || 0);
      if (!updatedAt || Date.now() - updatedAt > CHAT_CONTEXT_TTL_MS) {
        localStorage.removeItem(CHAT_STORAGE_KEY);
        return;
      }
      state.chatHistory = parsed.history.slice(-8);
      state.chatUpdatedAt = updatedAt;
      state.chatContextExcluded = false;

      $("chat-messages").innerHTML = "";
      state.chatHistory.forEach((turn) => {
        appendChatBubble(
          turn.role === "user" ? "user" : "assistant",
          escapeHtml(turn.text).replace(/\n/g, "<br>")
        );
      });
      $("chat-prebolus-bar").classList.remove("hidden");
    } catch (_) {}
  }

  function getFreshChatContextText() {
    if (state.chatContextExcluded || !state.chatHistory.length || !state.chatUpdatedAt) {
      return "";
    }
    if (Date.now() - state.chatUpdatedAt > CHAT_CONTEXT_TTL_MS) {
      return "";
    }
    return state.chatHistory
      .slice(-8)
      .map((h) => `${h.role === "user" ? "Användare" : "Efterklok"}: ${h.text}`)
      .join("\n")
      .slice(0, 2900);
  }

  function renderChatContextBanner() {
    const banner = $("chat-context-banner");
    const textEl = $("chat-context-text");
    if (!banner || !textEl) return;
    const ctx = getFreshChatContextText();
    if (!ctx) {
      banner.classList.add("hidden");
      textEl.textContent = "";
      return;
    }
    const firstUser = state.chatHistory.find((h) => h.role === "user");
    const snippet = firstUser ? firstUser.text.slice(0, 42) + (firstUser.text.length > 42 ? "…" : "") : "chat";
    textEl.textContent = t("meal.chat_ctx_banner", { snippet });
    banner.classList.remove("hidden");
  }

  $("btn-dismiss-chat-context").addEventListener("click", () => {
    state.chatContextExcluded = true;
    renderChatContextBanner();
    showToast(t("meal.chat_ctx_excluded"));
  });

  function renderChatPhotoPreview() {
    const box = $("chat-photo-preview");
    if (!state.chatPendingImages.length) {
      box.classList.add("hidden");
      box.innerHTML = "";
      return;
    }
    box.classList.remove("hidden");
    box.innerHTML =
      state.chatPendingImages
        .map(
          (item, idx) => `<div class="chat-thumb-wrap">
            <img src="${item.previewUrl}" alt="Chat photo ${idx + 1}">
            <button type="button" class="chat-thumb-remove" data-rm-chat-img="${idx}" title="${escapeHtml(t("meal.remove_photo"))}">✕</button>
          </div>`
        )
        .join("") +
      `<span class="muted small">${escapeHtml(t("chat.temp_photo_hint"))}</span>`;

    box.querySelectorAll("[data-rm-chat-img]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const idx = Number(btn.dataset.rmChatImg);
        const removed = state.chatPendingImages.splice(idx, 1);
        if (removed[0]) URL.revokeObjectURL(removed[0].previewUrl);
        renderChatPhotoPreview();
      });
    });
  }

  $("chat-image-input").addEventListener("change", async (e) => {
    const files = Array.from(e.target.files || []);
    e.target.value = "";
    if (!files.length) return;

    for (const file of files) {
      if (state.chatPendingImages.length >= MAX_CHAT_PHOTOS) {
        showToast(t("chat.max_photos", { max: MAX_CHAT_PHOTOS }));
        break;
      }
      try {
        const blob = await resizeImageToBlob(file, 1024);
        const base64 = await blobToBase64(blob);
        const previewUrl = URL.createObjectURL(blob);
        state.chatPendingImages.push({
          blob,
          previewUrl,
          base64,
          mimeType: blob.type || "image/webp",
        });
      } catch (err) {
        showToast(t("chat.photo_read_err", { msg: err.message }));
      }
    }
    renderChatPhotoPreview();
  });

  $("btn-chat-clear").addEventListener("click", () => {
    state.chatHistory = [];
    state.chatUpdatedAt = null;
    state.chatContextExcluded = false;
    saveChatContextToStorage();
    renderChatContextBanner();
    state.chatPendingImages.forEach((item) => URL.revokeObjectURL(item.previewUrl));
    state.chatPendingImages = [];
    state.chatSentImages.forEach((item) => URL.revokeObjectURL(item.previewUrl));
    state.chatSentImages = [];
    renderChatPhotoPreview();
    $("chat-messages").innerHTML = "";
    $("chat-messages").classList.add("hidden");
    const emptyHint = $("chat-empty-hint");
    if (emptyHint) emptyHint.classList.remove("hidden");
    $("btn-chat-clear").classList.add("hidden");
    $("chat-prebolus-bar").classList.add("hidden");
    $("chat-move-meal-row").classList.add("hidden");
    $("chat-prebolus-input").value = "";
  });

  $("btn-chat-to-meal").addEventListener("click", () => {
    if (!state.chatSentImages.length) return;
    if ($("meal-form-section").classList.contains("is-locked")) {
      resetMealForm();
    }
    let added = 0;
    for (const item of state.chatSentImages) {
      if (state.imageItems.length >= MAX_MEAL_PHOTOS) break;
      state.imageItems.push({
        blob: item.blob,
        previewUrl: URL.createObjectURL(item.blob),
      });
      added++;
    }
    renderPreviewGrid();
    switchTab("tab-meal");
    window.scrollTo({ top: 0, behavior: "smooth" });
    const pluralSuffix = i18n.getLang() === "sv" ? (added > 1 ? "er" : "") : (added > 1 ? "s" : "");
    showToast(
      added > 0
        ? t("chat.moved_to_meal", { n: added, s: pluralSuffix })
        : t("chat.meal_photos_full", { max: MAX_MEAL_PHOTOS })
    );
  });

  $("btn-followup-chat").addEventListener("click", () => {
    const m = state.lastMealData;
    if (!m) return;
    const fpuVal = m.macros.fpu != null
      ? Number(m.macros.fpu)
      : Number(((m.macros.fat_g * 9 + m.macros.protein_g * 4) / 100).toFixed(1));
    const cShort = t("common.carbs_short");
    const fShort = t("common.fat_short");
    const pShort = t("common.protein_short");
    const compTxt = m.components && m.components.length
      ? ` (${m.components.map((c) => `${c.name} ${c.carbs_g}g ${cShort}`).join(", ")})`
      : "";
    const mealSummary = t("chat.followup_summary", {
      dish: m.dish_name,
      c: m.macros.carbs_g,
      f: m.macros.fat_g,
      p: m.macros.protein_g,
      fpu: fpuVal.toFixed(1),
      comp: compTxt,
    });
    const adviceTxt = m.initial_advice || "";

    state.chatHistory = [
      { role: "user", text: mealSummary },
      { role: "assistant", text: adviceTxt },
    ];
    state.chatUpdatedAt = Date.now();
    state.chatContextExcluded = false;
    saveChatContextToStorage();
    renderChatContextBanner();
    $("chat-messages").innerHTML = "";
    appendChatBubble(
      "assistant",
      `<div class="small muted mb-8">🍽️ <strong>${escapeHtml(m.dish_name)}</strong> (${m.macros.carbs_g}g ${cShort} · ${m.macros.fat_g}g ${fShort} · ${m.macros.protein_g}g ${pShort} · FPU ${fpuVal.toFixed(1)})</div>` +
      `<div>${escapeHtml(adviceTxt).replace(/\n/g, "<br>")}</div>`
    );
    switchTab("tab-chat");
    const input = $("chat-input");
    input.placeholder = t("chat.followup_placeholder");
    setTimeout(() => input.focus(), 120);
  });

  async function saveChatPrebolus() {
    const input = $("chat-prebolus-input");
    const units = parseFloat(input.value);
    if (!units || units <= 0) {
      showToast(t("meal.invalid_dose"));
      return;
    }
    const btn = $("btn-chat-prebolus");
    btn.disabled = true;
    btn.textContent = "⏳";
    try {
      const lastUserMsg = [...state.chatHistory].reverse().find((m) => m.role === "user");
      const pb = await apiFetch("/api/boluses/pending", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          insulin_u: units,
          note: lastUserMsg ? lastUserMsg.text.slice(0, 80) : null,
        }),
      });
      renderPendingBolusBanner(pb);
      input.value = "";
      const hhmm = new Date(pb.given_at).toLocaleTimeString(localeTag(), { hour: "2-digit", minute: "2-digit" });
      const nsTxt = pb.nightscout_synced ? t("chat.prebolus_synced_ns") : t("chat.prebolus_local");
      appendChatBubble(
        "assistant",
        `<span class="insulin-status-ok small" style="display:block">${escapeHtml(t("chat.prebolus_saved_bubble", { u: pb.insulin_u, time: hhmm, ns: nsTxt }))}</span>`
      );
      showToast(t("chat.prebolus_toast", { u: pb.insulin_u }));
    } catch (err) {
      showToast(t("common.error", { msg: err.message }));
    } finally {
      btn.disabled = false;
      btn.textContent = t("common.log");
    }
  }

  $("btn-chat-prebolus").addEventListener("click", saveChatPrebolus);
  $("chat-prebolus-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      saveChatPrebolus();
    }
  });

  $("chat-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const input = $("chat-input");
    const text = input.value.trim();
    const pendingImgs = state.chatPendingImages.splice(0, state.chatPendingImages.length);
    if (!text && !pendingImgs.length) return;
    renderChatPhotoPreview();

    const btn = $("btn-chat-send");
    input.value = "";
    btn.disabled = true;

    const imgThumbsHtml = pendingImgs.length
      ? `<div class="chat-bubble-imgs">${pendingImgs
          .map((im) => `<img src="${im.previewUrl}" alt="Bifogad bild">`)
          .join("")}</div>`
      : "";
    const textHtml = text ? `<div>${escapeHtml(text)}</div>` : `<div class="small">${escapeHtml(t("chat.attached_photo_label"))}</div>`;
    appendChatBubble("user", `${imgThumbsHtml}${textHtml}`);
    const loadingBubble = appendChatBubble(
      "assistant",
      `<span class="muted">${escapeHtml(pendingImgs.length ? t("chat.analyzing_photo") : t("chat.searching"))}</span>`
    );

    if (pendingImgs.length) {
      pendingImgs.forEach((im) => {
        state.chatSentImages.push({ blob: im.blob, previewUrl: im.previewUrl });
      });
      while (state.chatSentImages.length > MAX_MEAL_PHOTOS) {
        const dropped = state.chatSentImages.shift();
        if (dropped) URL.revokeObjectURL(dropped.previewUrl);
      }
      $("chat-move-meal-row").classList.remove("hidden");
    }

    try {
      const chatPayload = {
        message: text,
        history: state.chatHistory.slice(-8),
        images: pendingImgs.map((im) => ({
          data_base64: im.base64,
          mime_type: im.mimeType,
        })),
      };
      const chatCoords =
        state.mealLocation ||
        (state.historyNearbyCoords &&
          state.historyNearbyCoords.isCurrentLocation &&
          Date.now() - state.historyNearbyCoords.at < 10 * 60 * 1000
          ? state.historyNearbyCoords
          : null);
      if (chatCoords) {
        chatPayload.lat = chatCoords.lat;
        chatPayload.lon = chatCoords.lon;
      }

      const data = await apiFetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(chatPayload),
      });

      const historyUserText = text || t("chat.photo_history_tag");
      state.chatHistory.push({ role: "user", text: historyUserText });
      state.chatHistory.push({ role: "assistant", text: data.reply });
      if (state.chatHistory.length > 8) {
        state.chatHistory = state.chatHistory.slice(-8);
      }
      state.chatUpdatedAt = Date.now();
      state.chatContextExcluded = false;
      saveChatContextToStorage();
      renderChatContextBanner();

      const tags = [];
      if (data.current_bg && data.current_bg.mmol != null) {
        const arrow = data.current_bg.arrow ? ` ${escapeHtml(data.current_bg.arrow)}` : "";
        tags.push(`<span class="chat-bg-tag">${t("chat.bg_now", { mmol: data.current_bg.mmol, arrow, age: data.current_bg.age_min })}</span>`);
      }
      if (data.iob_u != null) {
        tags.push(`<span class="chat-bg-tag">💉 IOB: ${data.iob_u}${unitIns()}</span>`);
      } else if (data.recent_insulin && data.recent_insulin.length > 0) {
        const latest = data.recent_insulin[0];
        tags.push(`<span class="chat-bg-tag">${t("chat.last_4h_ins", { u: latest.u, min: latest.minutes_ago })}</span>`);
      }
      if (data.cob_g != null && data.cob_g > 0) {
        tags.push(`<span class="chat-bg-tag">🍽️ COB: ~${data.cob_g}g</span>`);
      }
      const tagsHtml = tags.length ? `<div class="chat-tags-row">${tags.join("")}</div>` : "";

      let refsHtml = "";
      if (data.referenced_meals && data.referenced_meals.length > 0) {
        const refs = data.referenced_meals;
        const curvesCount = refs.filter((r) => r.curve_data && r.curve_data.cgm && r.curve_data.cgm.length >= 2).length;
        const collapseCurves = refs.length >= 2;
        const overlayBtnHtml = curvesCount >= 2
          ? `<div class="chat-overlay-wrap">
               <button type="button" class="text-btn-muted chat-overlay-toggle">${t("chat.compare_overlay")}</button>
               <div class="chat-overlay-box hidden">${renderOverlayCurvesSvg(refs)}</div>
             </div>`
          : "";

        refsHtml = `<div class="chat-refs">${overlayBtnHtml}${refs
          .map((s) => {
            const badge = statusLabel(s.eval_status);
            const ins = s.insulin_total_u != null ? ` • 💉 ${s.insulin_total_u}${unitIns()}` : "";
            const placeTag = s.place_label
              ? `<span class="same-place-tag">📍 ${escapeHtml(s.place_label)}</span>`
              : "";
            const svg = renderCurveSvg(s.curve_data, { compact: true });
            const peakLbl = s.bg_peak != null ? t("chat.peak_lbl", { peak: s.bg_peak }) : "";
            const curveHtml = svg
              ? (collapseCurves
                  ? `<details class="chat-curve-details"><summary>${t("chat.show_curve", { peak: peakLbl })}</summary>${svg}</details>`
                  : `<div class="mt-8">${svg}</div>`)
              : "";
            return `<div class="similar-item">
              <strong>${escapeHtml(s.dish_name)}</strong>${placeTag} (${formatLocalTime(s.eaten_at)} • ${badge}${ins})<br>
              <span class="muted">${escapeHtml(s.ai_lesson || "")}</span>
              ${curveHtml}
            </div>`;
          })
          .join("")}</div>`;
      }

      const replyHtml = escapeHtml(data.reply).replace(/\n/g, "<br>");
      loadingBubble.innerHTML = `${tagsHtml}<div>${replyHtml}</div>${refsHtml}`;
      const overlayToggle = loadingBubble.querySelector(".chat-overlay-toggle");
      if (overlayToggle) {
        overlayToggle.addEventListener("click", () => {
          const box = loadingBubble.querySelector(".chat-overlay-box");
          if (!box) return;
          const hidden = box.classList.toggle("hidden");
          overlayToggle.textContent = hidden ? t("chat.compare_overlay") : t("meal.hide_overlay");
        });
      }
      $("chat-prebolus-bar").classList.remove("hidden");
    } catch (err) {
      loadingBubble.innerHTML = `<span class="error-text">${escapeHtml(t("common.error", { msg: err.message }))}</span>`;
    } finally {
      btn.disabled = false;
      $("chat-messages").scrollTop = $("chat-messages").scrollHeight;
    }
  });

  // --- Tab 2: Activities ---
  bindChipGroup("act-type-chips", (c) => { state.actType = c.dataset.type; });
  bindChipGroup("act-duration-chips", (c) => { state.actDurationMin = Number(c.dataset.min); });
  bindChipGroup("act-intensity-chips", (c) => { state.actIntensity = c.dataset.val; });
  bindChipGroup("act-start-chips", (c) => {
    const val = c.dataset.offset;
    if (val === "custom") {
      state.actStartOffset = "custom";
      $("act-custom-time").value = toDatetimeLocalValue(new Date());
      $("act-custom-time").classList.remove("hidden");
    } else {
      state.actStartOffset = Number(val);
      $("act-custom-time").classList.add("hidden");
    }
  });

  $("btn-save-activity").addEventListener("click", async () => {
    const startedAt =
      state.actStartOffset === "custom" && $("act-custom-time").value
        ? new Date($("act-custom-time").value).toISOString()
        : new Date(Date.now() + Number(state.actStartOffset) * 60000).toISOString();

    try {
      await apiFetch("/api/activities", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          activity_type: state.actType,
          started_at: startedAt,
          duration_min: state.actDurationMin,
          intensity: state.actIntensity,
          note: $("act-note").value.trim() || null,
        }),
      });
      $("act-note").value = "";
      showToast(t("act.saved_toast"));
      loadActivities();
    } catch (err) {
      showToast(t("common.error", { msg: err.message }));
    }
  });

  async function loadActivities() {
    try {
      const list = await apiFetch("/api/activities?days=7");
      const container = $("activity-list");
      if (!list.length) {
        container.innerHTML = `<p class="muted small">${escapeHtml(t("act.empty"))}</p>`;
        return;
      }
      container.innerHTML = list
        .map((a) => {
          const label = activityLabel(a.activity_type);
          const intenLbl = intensityLabel(a.intensity);
          const hr = a.avg_hr ? ` • ❤️ ${a.avg_hr} bpm` : "";
          const note = a.note ? ` • ${escapeHtml(a.note)}` : "";
          return `<div class="activity-row">
            <div>
              <strong>${label}</strong> (${a.duration_min}m, ${escapeHtml(intenLbl)}${hr})<br>
              <span class="muted small">${formatLocalTime(a.started_at)}${note}</span>
            </div>
            <button type="button" class="del-btn" data-del-act="${a.id}">✕</button>
          </div>`;
        })
        .join("");

      container.querySelectorAll("[data-del-act]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          await apiFetch(`/api/activities/${btn.dataset.delAct}`, { method: "DELETE" });
          loadActivities();
        });
      });

      // Förmarkera kommande aktivitet i Flik 1 om en är planerad inom 4h
      const now = Date.now();
      const upcoming = list.find((a) => {
        const diffMin = (new Date(a.started_at).getTime() - now) / 60000;
        return diffMin >= -15 && diffMin <= 240;
      });
      if (upcoming && state.mealActivityType === "none") {
        const matchChip = $("meal-activity-chips").querySelector(`[data-type="${upcoming.activity_type}"]`);
        if (matchChip) matchChip.click();
      }
    } catch (_) {}
  }

  async function loadHealthSummary() {
    try {
      const data = await apiFetch("/api/health/today");
      const pills = [];
      if (data.steps_today != null) {
        const s2h = data.steps_last_2h ? ` (+${data.steps_last_2h.toLocaleString(localeTag())} / 2h)` : "";
        pills.push(`<span class="health-stat-pill">${t("act.steps", { steps: data.steps_today.toLocaleString(localeTag()), s2h })}</span>`);
      }
      if (data.resting_hr != null) {
        let deltaTxt = "";
        let warnCls = "";
        if (data.resting_hr_delta != null && Math.abs(data.resting_hr_delta) >= 2) {
          const sign = data.resting_hr_delta > 0 ? "+" : "";
          deltaTxt = ` (${sign}${data.resting_hr_delta})`;
          if (data.resting_hr_delta >= 4) warnCls = " stat-warn";
        }
        pills.push(`<span class="health-stat-pill${warnCls}">${t("act.resting_hr", { hr: data.resting_hr, delta: deltaTxt })}</span>`);
      }
      if (data.sleep_hours != null) {
        const warnCls = data.sleep_hours < 6.0 ? " stat-warn" : "";
        pills.push(`<span class="health-stat-pill${warnCls}">${t("act.sleep", { h: data.sleep_hours })}</span>`);
      }
      if (data.latest_hr != null) {
        pills.push(`<span class="health-stat-pill">${t("act.latest_hr", { hr: data.latest_hr })}</span>`);
      }

      const el = $("health-summary-text");
      const metaEl = $("health-sync-meta");
      if (pills.length) {
        el.innerHTML = pills.join("");
      } else {
        el.innerHTML = `<span class="muted small">${t("act.watch_empty")}</span>`;
      }
      if (data.last_sync_at) {
        metaEl.textContent = t("act.last_sync", { time: formatLocalTime(data.last_sync_at) });
        metaEl.classList.remove("hidden");
      } else {
        metaEl.classList.add("hidden");
      }
    } catch (_) {}
  }

  // --- Tab 3: History, Inline SVG 5h Chart, Overlay Compare & Pattern Insights ---
  function setActiveHistoryFilterChip(filterVal) {
    $("history-filter-chips").querySelectorAll(".chip").forEach((c) => {
      c.classList.toggle("active", c.dataset.filter === filterVal);
    });
  }

  function renderHistoryPlaceBanner() {
    const banner = $("history-place-banner");
    const textEl = $("history-place-banner-text");
    if (!banner || !textEl) return;
    if (state.historyFilter === "nearby" && state.historyNearbyCoords) {
      const lbl = state.historyNearbyCoords.isCurrentLocation
        ? t("hist.nearby_your_pos")
        : (state.historyNearbyCoords.label || t("hist.nearby_this_place"));
      textEl.textContent = t("hist.nearby_banner", { label: lbl });
      banner.classList.remove("hidden");
    } else {
      banner.classList.add("hidden");
      textEl.textContent = "";
    }
  }

  $("btn-clear-history-place").addEventListener("click", () => {
    state.historyFilter = "all";
    state.historyNearbyCoords = null;
    setActiveHistoryFilterChip("all");
    renderHistoryPlaceBanner();
    loadHistory();
  });

  bindChipGroup("history-filter-chips", async (c) => {
    const nextFilter = c.dataset.filter;
    if (nextFilter === "nearby") {
      const prevFilter = state.historyFilter;
      const freshCurrent =
        state.historyNearbyCoords &&
        state.historyNearbyCoords.isCurrentLocation &&
        Date.now() - state.historyNearbyCoords.at < 2 * 60 * 1000;
      if (!freshCurrent) {
        showToast(t("hist.fetching_gps"));
        try {
          const pos = await requestCurrentPosition();
          state.historyNearbyCoords = {
            lat: pos.lat,
            lon: pos.lon,
            label: t("hist.nearby_your_pos"),
            at: Date.now(),
            isCurrentLocation: true,
          };
        } catch (err) {
          showToast(t("hist.gps_failed", { msg: err.message || t("meal.location_check_perm") }));
          const fallback = prevFilter === "nearby" ? "all" : prevFilter;
          state.historyFilter = fallback;
          setActiveHistoryFilterChip(fallback);
          renderHistoryPlaceBanner();
          return;
        }
      }
      state.historyFilter = "nearby";
      renderHistoryPlaceBanner();
      loadHistory();
      return;
    }

    state.historyFilter = nextFilter;
    renderHistoryPlaceBanner();
    loadHistory();
  });

  bindChipGroup("history-tod-chips", (c) => {
    state.historyTimeOfDay = c.dataset.tod;
    loadHistory();
  });

  async function loadLatestInsights() {
    state.insightsLoadedOnce = true;
    try {
      const data = await apiFetch("/api/jobs/insights/latest");
      if (data) {
        state.latestInsights = data;
        renderInsightsPanel(data, { expanded: false });
      }
    } catch (_) {}
  }

  function renderInsightsPanel(data, { expanded = true } = {}) {
    const panel = $("insights-panel");
    const hint = $("insights-meta-hint");
    if (!data) {
      panel.classList.add("hidden");
      hint.textContent = "";
      return;
    }
    hint.textContent = t("hist.insights_cached_hint", {
      time: formatLocalTime(data.generated_at),
      n: data.meals_analyzed,
    });
    const tirBadge = data.avg_tir_pct != null
      ? `<span class="badge badge-in_range">${t("hist.insights_avg_tir", { tir: data.avg_tir_pct })}</span>`
      : "";
    const todHtml = (data.time_of_day_stats || [])
      .map((s) => {
        const tir = s.avg_tir_pct != null ? ` · ${s.avg_tir_pct}%` : "";
        return `<span class="tod-stat-chip">${escapeHtml(s.label.split(" ")[0])} ${escapeHtml(s.label.split(" ")[1] || "")}: ${s.in_range}/${s.total}${tir}</span>`;
      })
      .join("");
    const patternsHtml = (data.patterns || [])
      .map(
        (p) => `<div class="insight-item">
          <div class="insight-item-title">${escapeHtml(p.title)}</div>
          <div>${escapeHtml(p.observation)}</div>
          <div class="insight-item-rec">→ ${escapeHtml(p.recommendation)}</div>
        </div>`
      )
      .join("");

    panel.innerHTML = `
      <div class="insights-header">
        <div>
          <span class="field-label" style="margin-bottom:0">${escapeHtml(t("hist.insights_title", { n: data.meals_analyzed }))}</span>
          ${tirBadge}
        </div>
        <div class="compare-mode-toggle">
          <button type="button" class="text-btn-muted" id="btn-insights-refresh">${t("hist.insights_refresh")}</button>
          <button type="button" class="text-btn-danger" id="btn-insights-close">✕</button>
        </div>
      </div>
      <div class="muted small mt-8">${escapeHtml(t("hist.insights_analyzed_at", {
        time: formatLocalTime(data.generated_at),
        tag: data.cached ? t("hist.insights_tag_cached") : t("hist.insights_tag_fresh"),
      }))}</div>
      ${todHtml ? `<div class="tod-stats-row">${todHtml}</div>` : ""}
      <p class="insights-summary">${escapeHtml(data.summary)}</p>
      <details ${expanded ? "open" : ""} class="chat-curve-details">
        <summary>${escapeHtml(t("hist.insights_show_patterns", { n: data.patterns.length }))}</summary>
        ${patternsHtml}
      </details>
    `;
    panel.classList.remove("hidden");

    $("btn-insights-refresh").addEventListener("click", triggerNewInsights);
    $("btn-insights-close").addEventListener("click", () => panel.classList.add("hidden"));
  }

  async function triggerNewInsights() {
    const btn = $("btn-run-insights");
    const refreshBtn = $("btn-insights-refresh");
    btn.disabled = true;
    btn.textContent = t("hist.insights_running");
    if (refreshBtn) refreshBtn.disabled = true;
    try {
      const data = await apiFetch("/api/jobs/insights", { method: "POST" });
      state.latestInsights = data;
      renderInsightsPanel(data, { expanded: true });
      showToast(t("hist.insights_updated"));
    } catch (err) {
      showToast(t("common.error", { msg: err.message }));
    } finally {
      btn.disabled = false;
      btn.textContent = t("hist.insights_btn");
      if (refreshBtn) refreshBtn.disabled = false;
    }
  }

  $("btn-run-insights").addEventListener("click", () => {
    const panel = $("insights-panel");
    if (state.latestInsights && panel.classList.contains("hidden")) {
      renderInsightsPanel(state.latestInsights, { expanded: true });
      return;
    }
    triggerNewInsights();
  });

  let searchTimer = null;
  $("history-search").addEventListener("input", (e) => {
    state.historySearch = e.target.value.trim();
    clearTimeout(searchTimer);
    searchTimer = setTimeout(loadHistory, 250);
  });

  function renderCurveSvg(curve, opts = {}) {
    if (!curve || !curve.cgm || curve.cgm.length < 2) {
      return "";
    }
    const compact = Boolean(opts.compact);
    const W = 340, H = compact ? 92 : 135, padL = 26, padR = 8, padT = compact ? 15 : 18, padB = compact ? 14 : 20;
    const plotW = W - padL - padR;
    const plotH = H - padT - padB;
    const minT = -30, maxT = 300;
    const maxV = Math.max(14, ...curve.cgm.map((p) => p.v + 1));
    const minV = Math.min(3, ...curve.cgm.map((p) => p.v - 0.5));

    const x = (t) => padL + ((t - minT) / (maxT - minT)) * plotW;
    const y = (v) => padT + ((maxV - v) / (maxV - minV)) * plotH;

    const tLow = curve.target_low ?? 4.0;
    const tHigh = curve.target_high ?? 10.0;

    // Aktivitetszoner (varva textetiketter i höjdled om flera pass ligger tätt)
    const sortedActs = [...(curve.activities || [])].sort((a, b) => a.t_start - b.t_start);
    const actRectParts = [];
    const actLabelParts = [];
    const rowEndX = [];
    const rowStep = compact ? 10 : 14;
    const maxRows = compact ? 2 : 3;

    sortedActs.forEach((a, idx) => {
      const x1 = x(a.t_start);
      const w = Math.max(4, x(a.t_end) - x1);
      actRectParts.push(
        `<rect x="${x1.toFixed(1)}" y="${padT}" width="${w.toFixed(1)}" height="${plotH}" fill="rgba(168,85,247,0.18)" />`
      );
      const labelTxt = String(a.label || "");
      const estW = Math.max(28, labelTxt.length * 4.7 + 6);
      const labelX = Math.max(padL + 2, Math.min(x1 + 2, W - padR - estW));

      let rowIdx = -1;
      for (let r = 0; r < maxRows; r++) {
        if (rowEndX[r] == null || labelX >= rowEndX[r] + 4) {
          rowIdx = r;
          break;
        }
      }
      if (rowIdx === -1) {
        rowIdx = idx % maxRows;
      }
      rowEndX[rowIdx] = Math.max(rowEndX[rowIdx] ?? 0, labelX + estW);
      const labelY = padT + 10 + rowIdx * rowStep;
      actLabelParts.push(
        `<text x="${labelX.toFixed(1)}" y="${labelY.toFixed(1)}" font-size="8" fill="#c084fc">${escapeHtml(labelTxt)}</text>`
      );
    });
    const actRects = actRectParts.join("") + actLabelParts.join("");

    // Överlappande måltider
    const ovLines = (curve.overlapping_meals || [])
      .map((ov) => {
        const ox = x(ov.t).toFixed(1);
        return `<line x1="${ox}" y1="${padT}" x2="${ox}" y2="${padT + plotH}" stroke="#f59e0b" stroke-dasharray="3,2" stroke-width="1"/>
                <text x="${ox}" y="${padT - 4}" font-size="8" fill="#fbbf24" text-anchor="middle">🍽️</text>`;
      })
      .join("");

    // Korrigeringar (Flik 4: motion, extra insulin, snabba KH)
    const corrMarks = (curve.corrections || [])
      .filter((c) => c.t >= minT && c.t <= maxT)
      .map((c) => {
        const cx = x(c.t);
        const nearest = curve.cgm.reduce((best, p) =>
          Math.abs(p.t - c.t) < Math.abs(best.t - c.t) ? p : best
        );
        const cy = y(nearest.v);
        const color = c.kind === "exercise" ? "#c084fc" : c.kind === "insulin" ? "#38bdf8" : "#f59e0b";
        const amt = Number.isInteger(c.amount) ? c.amount : Number(c.amount.toFixed(1));
        let label = "";
        if (c.kind === "exercise") {
          if (c.note && /^(armhäv|push-?up)/i.test(c.note)) label = `💪${amt} ${t("corr.pushups_short")}`;
          else if (c.note) label = `💪${c.note.slice(0, 10)}`;
          else label = `💪${amt}${c.unit}`;
        } else if (c.kind === "insulin") {
          label = `💉+${amt}${unitIns()}`;
        } else {
          label = `🍬${amt}g`;
        }
        const labelY = cy < padT + 20 ? Math.min(padT + plotH - 4, cy + 12) : Math.max(padT + 10, cy - 7);
        const anchor = cx > W - 44 ? "end" : cx < padL + 24 ? "start" : "middle";
        return `<circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="3.2" fill="${color}" stroke="#0b1120" stroke-width="1"/>
                <text x="${cx.toFixed(1)}" y="${labelY.toFixed(1)}" font-size="7.8" font-weight="700" fill="${color}" text-anchor="${anchor}">${escapeHtml(label)}</text>`;
      })
      .join("");

    // CGM-linje
    const pts = curve.cgm.map((p) => `${x(p.t).toFixed(1)},${y(p.v).toFixed(1)}`).join(" ");

    // Insulindoser
    const insMarks = (curve.insulin || [])
      .map((d) => {
        const ix = x(d.t).toFixed(1);
        return `<text x="${ix}" y="${padT - 5}" font-size="8.5" fill="#38bdf8" text-anchor="middle">▼${d.u}${unitIns()}</text>`;
      })
      .join("");

    const hourTicks = [0, 60, 120, 180, 240, 300]
      .map((m) => `<text x="${x(m).toFixed(1)}" y="${H - 4}" font-size="8.5" fill="#64748b" text-anchor="middle">${m / 60}h</text>`)
      .join("");

    return `<div class="svg-wrap">
      <svg viewBox="0 0 ${W} ${H}">
        <rect x="${padL}" y="${y(tHigh).toFixed(1)}" width="${plotW}" height="${(y(tLow) - y(tHigh)).toFixed(1)}" fill="rgba(34,197,94,0.12)" />
        <line x1="${padL}" y1="${y(tHigh).toFixed(1)}" x2="${W - padR}" y2="${y(tHigh).toFixed(1)}" stroke="#334155" stroke-dasharray="2,2" stroke-width="0.8"/>
        <line x1="${padL}" y1="${y(tLow).toFixed(1)}" x2="${W - padR}" y2="${y(tLow).toFixed(1)}" stroke="#334155" stroke-dasharray="2,2" stroke-width="0.8"/>
        <text x="2" y="${(y(tHigh) + 3).toFixed(1)}" font-size="8" fill="#64748b">${tHigh}</text>
        <text x="2" y="${(y(tLow) + 3).toFixed(1)}" font-size="8" fill="#64748b">${tLow}</text>
        ${actRects}
        <line x1="${x(0).toFixed(1)}" y1="${padT}" x2="${x(0).toFixed(1)}" y2="${padT + plotH}" stroke="#475569" stroke-dasharray="2,2" stroke-width="0.9"/>
        ${ovLines}
        <polyline fill="none" stroke="#38bdf8" stroke-width="2" stroke-linejoin="round" points="${pts}" />
        ${corrMarks}
        ${insMarks}
        ${hourTicks}
      </svg>
    </div>`;
  }

  function renderOverlayCurvesSvg(refs, opts = {}) {
    const withCurves = (refs || [])
      .filter((r) => r.curve_data && r.curve_data.cgm && r.curve_data.cgm.length >= 2)
      .slice(0, 5);
    if (withCurves.length < 2) return "";
    const mode = opts.mode === "delta" ? "delta" : "abs";
    const colors = ["#38bdf8", "#fbbf24", "#c084fc", "#4ade80", "#f87171"];
    const actIconMap = { gym: "🏋️", walk: "🚶", cycling: "🚴", running: "🏃", other: "⚡" };

    // Räkna hur många kurvor som har aktiviteter så vi ger ett eget smalt spår i toppen
    const actLaneBySeries = new Map();
    withCurves.forEach((r, idx) => {
      const acts = r.curve_data.activities || [];
      if (acts.length > 0) {
        actLaneBySeries.set(idx, actLaneBySeries.size);
      }
    });
    const numActLanes = actLaneBySeries.size;
    const laneH = 11;
    const actBandH = numActLanes > 0 ? numActLanes * laneH + 4 : 0;

    const W = 340;
    const padL = 28, padR = 8, padB = 16;
    const padT = 10 + actBandH;
    const H = 128 + actBandH;
    const plotW = W - padL - padR;
    const plotH = H - padT - padB;
    const minT = -30, maxT = 300;
    const x = (t) => padL + ((t - minT) / (maxT - minT)) * plotW;

    const series = withCurves.map((r) => {
      const pts = r.curve_data.cgm;
      if (mode === "delta") {
        const nearZero = pts.filter((p) => p.t >= -15 && p.t <= 15);
        const basePt = nearZero.length
          ? nearZero.reduce((b, p) => (Math.abs(p.t) < Math.abs(b.t) ? p : b))
          : pts[0];
        const baseV = basePt.v;
        return { ref: r, pts: pts.map((p) => ({ t: p.t, v: Number((p.v - baseV).toFixed(2)) })) };
      }
      return { ref: r, pts };
    });

    const allVals = series.flatMap((s) => s.pts.map((p) => p.v));
    const maxV = mode === "delta"
      ? Math.max(4, ...allVals.map((v) => v + 0.6))
      : Math.max(14, ...allVals.map((v) => v + 1));
    const minV = mode === "delta"
      ? Math.min(-2, ...allVals.map((v) => v - 0.6))
      : Math.min(3, ...allVals.map((v) => v - 0.5));
    const y = (v) => padT + ((maxV - v) / (maxV - minV)) * plotH;

    let bgGuides = "";
    if (mode === "delta") {
      const y0 = y(0).toFixed(1);
      const yTop = y(Math.floor(maxV)).toFixed(1);
      const yBot = y(Math.ceil(minV)).toFixed(1);
      bgGuides = `
        <line x1="${padL}" y1="${y0}" x2="${W - padR}" y2="${y0}" stroke="#64748b" stroke-dasharray="3,2" stroke-width="1"/>
        <text x="2" y="${(Number(y0) + 3).toFixed(1)}" font-size="8" fill="#94a3b8">0</text>
        <text x="2" y="${(Number(yTop) + 3).toFixed(1)}" font-size="7.8" fill="#64748b">+${Math.floor(maxV)}</text>
        <text x="2" y="${(Number(yBot) + 3).toFixed(1)}" font-size="7.8" fill="#64748b">${Math.ceil(minV)}</text>`;
    } else {
      const tLow = withCurves[0].curve_data.target_low ?? 4.0;
      const tHigh = withCurves[0].curve_data.target_high ?? 10.0;
      bgGuides = `
        <rect x="${padL}" y="${y(tHigh).toFixed(1)}" width="${plotW}" height="${(y(tLow) - y(tHigh)).toFixed(1)}" fill="rgba(34,197,94,0.12)" />
        <line x1="${padL}" y1="${y(tHigh).toFixed(1)}" x2="${W - padR}" y2="${y(tHigh).toFixed(1)}" stroke="#334155" stroke-dasharray="2,2" stroke-width="0.8"/>
        <line x1="${padL}" y1="${y(tLow).toFixed(1)}" x2="${W - padR}" y2="${y(tLow).toFixed(1)}" stroke="#334155" stroke-dasharray="2,2" stroke-width="0.8"/>
        <text x="2" y="${(y(tHigh) + 3).toFixed(1)}" font-size="8" fill="#64748b">${tHigh}</text>
        <text x="2" y="${(y(tLow) + 3).toFixed(1)}" font-size="8" fill="#64748b">${tLow}</text>`;
    }

    // Färgkodade aktivitetsspår (smala balkar i överkant + diskret vertikal ton i kurvans färg)
    const actOverlayParts = [];
    withCurves.forEach((r, idx) => {
      if (!actLaneBySeries.has(idx)) return;
      const lane = actLaneBySeries.get(idx);
      const col = colors[idx];
      const barY = 5 + lane * laneH;
      (r.curve_data.activities || []).forEach((a) => {
        const x1 = x(a.t_start);
        const w = Math.max(5, x(a.t_end) - x1);
        const icon = actIconMap[a.type] || "⚡";
        const durMatch = String(a.label || "").match(/(\d+m)/);
        const shortLbl = durMatch ? `${icon}${durMatch[1]}` : `${icon}`;
        const txtX = Math.min(x1 + w + 2, W - padR - 24);
        actOverlayParts.push(
          `<rect x="${x1.toFixed(1)}" y="${padT}" width="${w.toFixed(1)}" height="${plotH}" fill="${col}" opacity="0.08" />` +
          `<rect x="${x1.toFixed(1)}" y="${barY.toFixed(1)}" width="${w.toFixed(1)}" height="5" rx="2.5" fill="${col}" opacity="0.9" />` +
          `<text x="${txtX.toFixed(1)}" y="${(barY + 5.5).toFixed(1)}" font-size="7.2" font-weight="700" fill="${col}">${escapeHtml(shortLbl)}</text>`
        );
      });
    });

    const polylines = series
      .map((s, idx) => {
        const ptsStr = s.pts.map((p) => `${x(p.t).toFixed(1)},${y(p.v).toFixed(1)}`).join(" ");
        return `<polyline fill="none" stroke="${colors[idx]}" stroke-width="1.9" stroke-linejoin="round" opacity="0.92" points="${ptsStr}" />`;
      })
      .join("");

    // Korrigeringsmarkörer (🍬/💉/💪) på respektive kurva i kurvans egen färg
    const corrOverlayParts = [];
    series.forEach((s, idx) => {
      const col = colors[idx];
      const corrs = (s.ref.curve_data.corrections || []).filter((c) => c.t >= minT && c.t <= maxT);
      corrs.forEach((c) => {
        const nearest = s.pts.reduce((best, p) =>
          Math.abs(p.t - c.t) < Math.abs(best.t - c.t) ? p : best
        );
        const cx = x(c.t);
        const cy = y(nearest.v);
        const amt = Number.isInteger(c.amount) ? c.amount : Number(c.amount.toFixed(1));
        const lbl = c.kind === "carbs"
          ? `🍬${amt}g`
          : c.kind === "insulin"
            ? `💉+${amt}${unitIns()}`
            : `💪${amt}${c.unit === "min" ? "m" : ""}`;
        const lblY = cy < padT + 14 ? Math.min(padT + plotH - 4, cy + 11) : Math.max(padT + 9, cy - 6);
        const anchor = cx > W - 38 ? "end" : cx < padL + 22 ? "start" : "middle";
        corrOverlayParts.push(
          `<circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="3.1" fill="${col}" stroke="#0b1120" stroke-width="1.2"/>` +
          `<text x="${cx.toFixed(1)}" y="${lblY.toFixed(1)}" font-size="7.4" font-weight="700" fill="${col}" text-anchor="${anchor}">${escapeHtml(lbl)}</text>`
        );
      });
    });

    const hourTicks = [0, 60, 120, 180, 240, 300]
      .map((m) => `<text x="${x(m).toFixed(1)}" y="${H - 3}" font-size="8" fill="#64748b" text-anchor="middle">${m / 60}h</text>`)
      .join("");

    const legend = withCurves
      .map((r, idx) => {
        const insVal = r.insulin_total_u ?? r.logged_insulin_u;
        const ins = insVal != null ? ` ${insVal}${unitIns()}` : "";
        const stEmoji = statusLabel(r.eval_status).split(" ")[0];
        const shortDt = r.eaten_at ? new Date(r.eaten_at).toLocaleDateString(localeTag(), { day: "numeric", month: "short" }) : "";

        const extras = [];
        (r.curve_data.activities || []).forEach((a) => {
          const icon = actIconMap[a.type] || "⚡";
          extras.push(`${icon} ${a.label}`);
        });
        (r.curve_data.corrections || []).forEach((c) => {
          const amt = Number.isInteger(c.amount) ? c.amount : Number(c.amount.toFixed(1));
          if (c.kind === "carbs") extras.push(`🍬 ${amt}g`);
          else if (c.kind === "insulin") extras.push(`💉 +${amt}${unitIns()}`);
          else extras.push(`💪 ${amt}${c.unit === "min" ? "m" : " " + c.unit}`);
        });
        const extraTxt = extras.length ? ` · ${extras.join(" · ")}` : "";

        return `<span class="chat-overlay-legend-item"><span class="chat-overlay-dot" style="background:${colors[idx]}"></span>${stEmoji} ${escapeHtml(r.dish_name)} (${shortDt}${ins}${escapeHtml(extraTxt)})</span>`;
      })
      .join("");

    return `<div class="svg-wrap">
      <svg viewBox="0 0 ${W} ${H}">
        ${bgGuides}
        ${actOverlayParts.join("")}
        <line x1="${x(0).toFixed(1)}" y1="${padT}" x2="${x(0).toFixed(1)}" y2="${padT + plotH}" stroke="#475569" stroke-dasharray="2,2" stroke-width="0.9"/>
        ${polylines}
        ${corrOverlayParts.join("")}
        ${hourTicks}
      </svg>
    </div>
    <div class="chat-overlay-legend">${legend}</div>`;
  }

  function renderComparePanel() {
    const panel = $("history-compare-panel");
    const selected = state.compareMealIds
      .map((id) => state.compareMealsById.get(id))
      .filter(Boolean);

    if (selected.length === 0) {
      panel.classList.add("hidden");
      panel.innerHTML = "";
      return;
    }

    const svgHtml = selected.length >= 2
      ? renderOverlayCurvesSvg(selected, { mode: state.compareMode })
      : `<p class="muted small mt-8">${escapeHtml(t("hist.compare_hint"))}</p>`;

    panel.innerHTML = `
      <div class="compare-panel-header">
        <span class="field-label" style="margin-bottom:0">${escapeHtml(t("hist.compare_title", { n: selected.length }))}</span>
        <div class="compare-mode-toggle">
          <button type="button" class="chip ${state.compareMode === "abs" ? "active" : ""}" data-cmp-mode="abs">${escapeHtml(t("hist.compare_abs"))}</button>
          <button type="button" class="chip ${state.compareMode === "delta" ? "active" : ""}" data-cmp-mode="delta">${escapeHtml(t("hist.compare_delta"))}</button>
          <button type="button" class="text-btn-danger" id="btn-clear-compare">${escapeHtml(t("common.clear"))}</button>
        </div>
      </div>
      ${svgHtml}
    `;
    panel.classList.remove("hidden");

    panel.querySelectorAll("[data-cmp-mode]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.compareMode = btn.dataset.cmpMode;
        renderComparePanel();
      });
    });
    $("btn-clear-compare").addEventListener("click", () => {
      state.compareMealIds = [];
      state.compareMealsById.clear();
      renderComparePanel();
      document.querySelectorAll("[data-compare-meal]").forEach((b) => {
        b.classList.remove("active");
        b.textContent = t("hist.compare_btn");
      });
    });
  }

  async function loadHistory() {
    const isNearby = state.historyFilter === "nearby" && Boolean(state.historyNearbyCoords);
    const params = new URLSearchParams({
      filter: isNearby ? "all" : state.historyFilter,
      time_of_day: state.historyTimeOfDay,
      limit: "30",
    });
    if (state.historySearch) params.set("q", state.historySearch);
    if (isNearby) {
      params.set("lat", String(state.historyNearbyCoords.lat));
      params.set("lon", String(state.historyNearbyCoords.lon));
      params.set("radius_m", "150");
    }
    renderHistoryPlaceBanner();

    try {
      const meals = await apiFetch(`/api/meals?${params.toString()}`);
      const container = $("history-list");
      if (!meals.length) {
        container.innerHTML = `<div class="card muted">${escapeHtml(
          isNearby ? t("hist.empty_nearby") : t("hist.empty")
        )}</div>`;
        return;
      }

      const fetchedById = new Map(meals.map((m) => [m.id, m]));
      for (const [id, m] of fetchedById.entries()) {
        if (state.compareMealsById.has(id)) state.compareMealsById.set(id, m);
      }

      const cShort = t("common.carbs_short");
      const fShort = t("common.fat_short");
      const pShort = t("common.protein_short");

      container.innerHTML = meals
        .map((m) => {
          const badgeText = statusLabel(m.eval_status);
          const insVal = m.insulin_total_u ?? m.logged_insulin_u;
          const insTxt = insVal != null ? ` • 💉 ${insVal}${unitIns()}` : "";
          const tirTxt = m.tir_5h_pct != null ? ` • ${m.tir_5h_pct}% TIR` : "";
          const steps5h = m.curve_data && m.curve_data.steps_5h > 0
            ? t("hist.steps_5h", { steps: Number(m.curve_data.steps_5h).toLocaleString(localeTag()) })
            : "";
          const fpuVal = m.macros.fpu != null
            ? Number(m.macros.fpu)
            : Number(((m.macros.fat_g * 9 + m.macros.protein_g * 4) / 100).toFixed(1));
          const fpuBadge = fpuVal >= 2.0
            ? `<span class="fpu-inline-warn">🐢 ${fpuVal.toFixed(1)} FPU</span>`
            : "";
          const compLine = m.components && m.components.length > 0
            ? `<div class="meal-components-line">${m.components.map((c) => `${escapeHtml(c.name)} ${c.carbs_g}g`).join(" · ")}</div>`
            : "";
          const hasGeo = m.lat != null && m.lon != null;
          let placeLine = "";
          if (hasGeo || m.place_label) {
            const distTxt = m.distance_m != null ? ` (~${m.distance_m} m)` : "";
            const labelTxt = m.place_label ? `${m.place_label}${distTxt}` : `${t("hist.place_saved")}${distTxt}`;
            const pillHtml = hasGeo
              ? `<button type="button" class="place-pill-btn" data-place-lat="${m.lat}" data-place-lon="${m.lon}" data-place-label="${escapeHtml(m.place_label || m.dish_name)}" title="${escapeHtml(t("hist.place_filter_title"))}">📍 ${escapeHtml(labelTxt)}</button>`
              : `<span class="place-pill-btn">📍 ${escapeHtml(labelTxt)}</span>`;
            const editLbl = m.place_label ? "✏️" : t("hist.name_place");
            placeLine = `<div class="meal-place-row">${pillHtml}<button type="button" class="place-edit-btn" data-edit-place="${m.id}" data-current-place="${escapeHtml(m.place_label || "")}" title="${escapeHtml(t("hist.edit_place_title"))}">${escapeHtml(editLbl)}</button></div>`;
          }
          const lessonHtml = m.ai_lesson
            ? `<div class="lesson-box">💡 ${escapeHtml(m.ai_lesson)}</div>`
            : "";

          const allUrls = [m.image_url, ...(m.extra_image_urls || [])];
          const extraBadge = allUrls.length > 1
            ? `<span class="thumb-count-badge">+${allUrls.length - 1}</span>`
            : "";

          const isMature = (Date.now() - new Date(m.eaten_at).getTime()) > (5 * 60 + 15) * 60000;
          const reevalBtn = isMature
            ? `<button type="button" class="text-btn-muted" data-reeval-meal="${m.id}">${escapeHtml(t("hist.reeval_btn"))}</button>`
            : "";

          const hasCurve = Boolean(m.curve_data && m.curve_data.cgm && m.curve_data.cgm.length >= 2);
          const isCompared = state.compareMealIds.includes(m.id);
          const compareBtn = hasCurve
            ? `<button type="button" class="compare-btn${isCompared ? " active" : ""}" data-compare-meal="${m.id}">${escapeHtml(isCompared ? t("hist.compare_selected") : t("hist.compare_btn"))}</button>`
            : "";

          return `<article class="meal-card">
            <div class="meal-card-top">
              <div class="meal-thumb-wrap">
                <img class="meal-thumb" src="${m.image_url}" alt="${escapeHtml(m.dish_name)}" data-full-imgs='${JSON.stringify(allUrls)}'>
                ${extraBadge}
              </div>
              <div class="meal-meta">
                <div class="meal-title-row">
                  <h3 class="meal-title">${escapeHtml(m.dish_name)}</h3>
                  <span class="badge badge-${m.eval_status}">${badgeText}</span>
                </div>
                <div class="meal-sub">${formatLocalTime(m.eaten_at)}${tirTxt}${insTxt}${steps5h}</div>
                <div class="meal-macros-line">${m.macros.carbs_g}g ${cShort} • ${m.macros.fat_g}g ${fShort} • ${m.macros.protein_g}g ${pShort}${fpuBadge}</div>
                ${placeLine}
                ${compLine}
              </div>
            </div>
            ${renderCurveSvg(m.curve_data)}
            ${lessonHtml}
            <div class="card-footer-actions">
              <div class="card-footer-left">
                ${compareBtn}
                ${reevalBtn}
              </div>
              <button type="button" class="text-btn-danger" data-del-meal="${m.id}">${escapeHtml(t("hist.delete_meal"))}</button>
            </div>
          </article>`;
        })
        .join("");

      renderComparePanel();

      container.querySelectorAll("[data-compare-meal]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const id = btn.dataset.compareMeal;
          const idx = state.compareMealIds.indexOf(id);
          if (idx >= 0) {
            state.compareMealIds.splice(idx, 1);
            state.compareMealsById.delete(id);
            btn.classList.remove("active");
            btn.textContent = t("hist.compare_btn");
          } else {
            if (state.compareMealIds.length >= 5) {
              showToast(t("hist.compare_max"));
              return;
            }
            const mealObj = fetchedById.get(id);
            if (!mealObj) return;
            state.compareMealIds.push(id);
            state.compareMealsById.set(id, mealObj);
            btn.classList.add("active");
            btn.textContent = t("hist.compare_selected");
          }
          renderComparePanel();
        });
      });

      container.querySelectorAll("[data-place-lat]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const lat = parseFloat(btn.dataset.placeLat);
          const lon = parseFloat(btn.dataset.placeLon);
          if (!Number.isFinite(lat) || !Number.isFinite(lon)) return;
          state.historyNearbyCoords = {
            lat,
            lon,
            label: btn.dataset.placeLabel || t("hist.nearby_this_place"),
            at: Date.now(),
            isCurrentLocation: false,
          };
          state.historyFilter = "nearby";
          setActiveHistoryFilterChip("nearby");
          loadHistory();
          window.scrollTo({ top: 0, behavior: "smooth" });
        });
      });

      container.querySelectorAll("[data-edit-place]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const mealId = btn.dataset.editPlace;
          const current = btn.dataset.currentPlace || "";
          const next = prompt(t("hist.edit_place_prompt"), current);
          if (next === null) return;
          try {
            await apiFetch(`/api/meals/${mealId}`, {
              method: "PATCH",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ place_label: next.trim() || null }),
            });
            showToast(next.trim() ? t("hist.place_saved_toast", { name: next.trim() }) : t("hist.place_removed_toast"));
            loadHistory();
          } catch (err) {
            showToast(t("common.error", { msg: err.message }));
          }
        });
      });

      container.querySelectorAll("[data-full-imgs]").forEach((img) => {
        img.addEventListener("click", () => {
          const urls = JSON.parse(img.dataset.fullImgs || "[]");
          $("modal-gallery").innerHTML = urls
            .map((u) => `<img src="${escapeHtml(u)}" alt="Meal photo">`)
            .join("");
          $("image-modal").classList.remove("hidden");
        });
      });

      container.querySelectorAll("[data-reeval-meal]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          btn.disabled = true;
          btn.textContent = t("hist.reeval_running");
          try {
            await apiFetch(`/api/meals/${btn.dataset.reevalMeal}/reevaluate`, { method: "POST" });
            showToast(t("hist.reeval_done"));
            loadHistory();
          } catch (err) {
            showToast(t("common.error", { msg: err.message }));
            btn.disabled = false;
            btn.textContent = t("hist.reeval_btn");
          }
        });
      });

      container.querySelectorAll("[data-del-meal]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          if (!confirm(t("hist.delete_confirm"))) return;
          const delId = btn.dataset.delMeal;
          await apiFetch(`/api/meals/${delId}`, { method: "DELETE" });
          const cmpIdx = state.compareMealIds.indexOf(delId);
          if (cmpIdx >= 0) state.compareMealIds.splice(cmpIdx, 1);
          state.compareMealsById.delete(delId);
          loadHistory();
        });
      });
    } catch (err) {
      showToast(t("hist.load_err", { msg: err.message }));
    }
  }

  $("image-modal").addEventListener("click", () => $("image-modal").classList.add("hidden"));

  // --- Tab 4: Corrections ---
  bindChipGroup("corr-time-chips", (chip) => {
    state.corrTimeMode = chip.dataset.mode;
    if (state.corrTimeMode === "offset") {
      state.corrOffsetMin = Number(chip.dataset.min);
      $("corr-custom-time").classList.add("hidden");
    } else {
      $("corr-custom-time").value = toDatetimeLocalValue(new Date());
      $("corr-custom-time").classList.remove("hidden");
    }
  });

  function computeCorrectionOccurredAt() {
    if (state.corrTimeMode === "custom" && $("corr-custom-time").value) {
      return new Date($("corr-custom-time").value).toISOString();
    }
    return new Date(Date.now() + (state.corrOffsetMin || 0) * 60000).toISOString();
  }

  async function saveCorrection({ kind, amount, unit, note }) {
    const syncNightscout = kind === "insulin"
      ? ($("corr-sync-ns") ? $("corr-sync-ns").checked : true)
      : kind === "carbs"
        ? ($("corr-carbs-sync-ns") ? $("corr-carbs-sync-ns").checked : true)
        : false;
    try {
      const res = await apiFetch("/api/corrections", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          occurred_at: computeCorrectionOccurredAt(),
          kind,
          amount,
          unit,
          note: note || null,
          sync_nightscout: syncNightscout,
        }),
      });
      const icon = kind === "exercise" ? "💪" : kind === "insulin" ? "💉" : "🍬";
      const nsNote = syncNightscout
        ? (res.nightscout_synced ? t("corr.ns_ok") : t("corr.ns_fail"))
        : "";
      const displayUnit = kind === "insulin" ? unitIns() : unit;
      showToast(t("corr.saved_toast", { icon, amt: amount, unit: displayUnit, note: note ? " · " + note : "", ns: nsNote }));
      loadCorrections();
    } catch (err) {
      showToast(t("common.error", { msg: err.message }));
    }
  }

  document.querySelectorAll(".corr-quick-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const kind = btn.dataset.kind;
      const amount = parseFloat(btn.dataset.amount);
      const unit = btn.dataset.unit;
      let note = btn.dataset.note || null;
      if (kind === "carbs") {
        note = $("corr-carbs-note").value.trim() || t("corr.note_fast_carbs");
      }
      saveCorrection({ kind, amount, unit, note });
    });
  });

  $("btn-corr-ex-custom").addEventListener("click", () => {
    const amount = parseFloat($("corr-ex-amount").value);
    if (!amount || amount <= 0) return showToast(t("corr.need_ex_amt"));
    const unit = $("corr-ex-unit").value;
    const note = $("corr-ex-note").value.trim() || t("corr.note_walk");
    $("corr-ex-amount").value = "";
    $("corr-ex-note").value = "";
    saveCorrection({ kind: "exercise", amount, unit, note });
  });

  $("btn-corr-ins-custom").addEventListener("click", () => {
    const amount = parseFloat($("corr-ins-amount").value);
    if (!amount || amount <= 0) return showToast(t("corr.need_ins_amt"));
    $("corr-ins-amount").value = "";
    saveCorrection({ kind: "insulin", amount, unit: "U", note: t("corr.note_correction") });
  });

  $("btn-corr-carbs-custom").addEventListener("click", () => {
    const amount = parseFloat($("corr-carbs-amount").value);
    if (!amount || amount <= 0) return showToast(t("corr.need_carbs_amt"));
    const note = $("corr-carbs-note").value.trim() || t("corr.note_fast_carbs");
    $("corr-carbs-amount").value = "";
    $("corr-carbs-note").value = "";
    saveCorrection({ kind: "carbs", amount, unit: "g", note });
  });

  async function loadCorrections() {
    try {
      const list = await apiFetch("/api/corrections?days=7");
      const container = $("correction-list");
      if (!container) return;
      if (!list.length) {
        container.innerHTML = `<p class="muted small">${escapeHtml(t("corr.empty"))}</p>`;
        return;
      }
      container.innerHTML = list
        .map((c) => {
          const icon = c.kind === "exercise" ? "💪" : c.kind === "insulin" ? "💉" : "🍬";
          const amt = Number.isInteger(c.amount) ? c.amount : Number(c.amount.toFixed(1));
          const prefix = c.kind === "insulin" ? "+" : "";
          const displayUnit = c.kind === "insulin" ? unitIns() : c.unit;
          const note = c.note ? ` · ${escapeHtml(c.note)}` : "";
          const nsTag = (c.kind === "insulin" || c.kind === "carbs")
            ? (c.nightscout_synced ? t("corr.ns_badge_ok") : t("corr.ns_badge_local"))
            : "";
          return `<div class="activity-row">
            <div>
              <strong>${icon} ${prefix}${amt} ${escapeHtml(displayUnit)}</strong>${note}<br>
              <span class="muted small">${formatLocalTime(c.occurred_at)}${nsTag}</span>
            </div>
            <button type="button" class="del-btn" data-del-corr="${c.id}" title="${escapeHtml(t("common.remove"))}">🗑️</button>
          </div>`;
        })
        .join("");

      container.querySelectorAll("[data-del-corr]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          await apiFetch(`/api/corrections/${btn.dataset.delCorr}`, { method: "DELETE" });
          loadCorrections();
        });
      });
    } catch (_) {}
  }

  // --- Manual Evaluation Trigger ---
  $("btn-run-eval").addEventListener("click", async () => {
    showToast(t("eval.running"));
    try {
      const res = await apiFetch("/api/jobs/evaluate", { method: "POST" });
      const extra = (res.synced_carbs || 0) + (res.synced_corrections || 0);
      showToast(
        t("eval.done", {
          ev: res.evaluated,
          rec: res.recovered_vision || 0,
          ins: res.synced_insulin,
          extra,
        })
      );
      if ($("tab-history").classList.contains("active")) loadHistory();
    } catch (err) {
      showToast(t("common.error", { msg: err.message }));
    }
  });

  // --- Init ---
  i18n.applyTranslations(document);
  syncQuickInsulinLabels();

  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }

  fetch("/api/auth/me", { credentials: "same-origin" })
    .then((r) => r.json())
    .then((d) => {
      if (d && d.locale) {
        i18n.initFromServerLocale(d.locale);
        syncQuickInsulinLabels();
      }
      if (d.authenticated) showApp();
      else showLogin();
    })
    .catch(() => showLogin());
})();
