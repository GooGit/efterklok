(() => {
  "use strict";

  const STORAGE_KEY = "efterklok_lang";

  const DICT = {
    en: {
      // Login & Topbar
      "login.subtitle": "Enter your PIN to unlock the app on this device.",
      "login.pin_placeholder": "PIN code",
      "login.unlock": "Unlock",
      "login.disclaimer":
        "Not a medical device. AI estimates and history are not medical advice or dosing prescriptions.",
      "topbar.live_bg_title": "Live CGM & IOB from Nightscout (click to refresh)",
      "topbar.sync_title": "Sync pending meals & Nightscout",
      "topbar.logout_title": "Log out",
      "topbar.lang_title": "Switch language (EN / SV)",
      "topbar.refreshing_bg": "Refreshing blood glucose...",
      "topbar.stale_bg_title": "Stale CGM data ({age} min ago) – click to refresh",
      "topbar.live_bg_tooltip": "CGM {mmol} mmol/L ({age}m), IOB {iob}U, COB {cob}g",

      // Common
      "common.error": "Error: {msg}",
      "common.not_logged_in": "Not logged in",
      "common.now": "Now",
      "common.other": "Other",
      "common.none": "None",
      "common.save": "Save",
      "common.clear": "Clear",
      "common.send": "Send",
      "common.log": "Log",
      "common.remove": "Remove",
      "common.unit_insulin": "U",
      "common.carbs_short": "C",
      "common.fat_short": "F",
      "common.protein_short": "P",

      // Status, Activity, Intensity, Speed
      "status.pending": "⏳ Awaiting review",
      "status.in_range": "🟢 In range",
      "status.high_early": "🟠 Early spike",
      "status.late_rise": "🟡 Late rise",
      "status.low": "🔴 Low",
      "status.rollercoaster": "🎢 Rollercoaster",
      "status.incomplete_data": "⚪ Missing CGM",
      "act.gym": "🏋️ Gym",
      "act.walk": "🚶 Walk",
      "act.cycling": "🚴 Cycling",
      "act.running": "🏃 Running",
      "act.other": "⚡ Other",
      "intensity.low": "low",
      "intensity.moderate": "moderate",
      "intensity.high": "high",
      "speed.fast": "Fast",
      "speed.medium": "Medium",
      "speed.slow_fat_protein": "Slow (fat/protein)",

      // Bottom Nav
      "nav.meal": "New Meal",
      "nav.chat": "Ask",
      "nav.activity": "Activity",
      "nav.correction": "Correct",
      "nav.history": "History",

      // Tab 1: New Meal
      "meal.pending_bolus": "💉 Pending pre-bolus: {u} U ({time}){sync}",
      "meal.pending_bolus_local": " (local)",
      "meal.pending_bolus_dismiss_title": "Dismiss pending pre-bolus",
      "meal.pending_bolus_dismissed": "Pending pre-bolus dismissed",
      "meal.chat_ctx_banner": "💬 Chat context attached: \"{snippet}\"",
      "meal.chat_ctx_dismiss_title": "Exclude chat context from this meal",
      "meal.chat_ctx_excluded": "Chat context excluded for this meal (still kept in Ask)",
      "meal.take_photo": "📸 Take photo",
      "meal.gallery": "🖼️ Gallery",
      "meal.remove_photo": "Remove photo",
      "meal.photo_count_more": "{count}/{max} photos • you can add {left} more (e.g. another angle or nutrition label)",
      "meal.photo_count_full": "{max}/{max} photos selected",
      "meal.max_photos": "Max {max} photos per meal",
      "meal.time_label": "Meal time",
      "meal.photo_chip": "📸 Photo",
      "meal.upcoming_activity": "Upcoming activity (optional)",
      "meal.start_time": "Start time",
      "meal.add_location": "📍 Add location (restaurant memory)",
      "meal.locating": "⏳ Getting GPS location...",
      "meal.location_fetched": "📍 Location added!",
      "meal.location_failed": "Could not get location: {msg}",
      "meal.location_check_perm": "check GPS permissions",
      "meal.location_clear_title": "Remove GPS location for this meal",
      "meal.location_exif": "GPS from photo",
      "meal.location_geo": "Current location",
      "meal.location_status_known": "📍 {src} · {count} previous here",
      "meal.location_status": "📍 {src}",
      "meal.nearby_hint": "🍽️ Known place ({count} previous within 150 m) – latest: {dish} ({badge}{ins})",
      "meal.place_placeholder": "Place / restaurant (optional, e.g. Pizzeria Napoli)...",
      "meal.note_placeholder": "Note (e.g. large portion, dessert)...",
      "meal.analyze_save": "✨ Analyze & Save",
      "meal.analyzing": "⏳ Analyzing...",
      "meal.saved_btn": "✅ Meal saved",
      "meal.saved_toast": "Meal saved!",
      "meal.carbs": "Carbs",
      "meal.fat": "Fat",
      "meal.protein": "Protein",
      "meal.fpu_warn": "🐢 {fpu} FPU (fat + protein) – risk of late rise",
      "meal.fpu_low": "FPU: {fpu} (low fat/protein impact)",
      "meal.advice_title": "⚠️ Memory & Insights",
      "meal.advice_empty": "No previous pitfalls found.",
      "meal.followup_chat": "💬 Reply / follow up in chat →",
      "meal.compare_similar": "📊 Compare similar curves",
      "meal.hide_overlay": "✕ Hide overlay",
      "meal.same_place": "Same place",
      "meal.gps_saved": "📍 GPS location saved",
      "meal.log_insulin_label": "💉 Log dose to Nightscout (xDrip+)",
      "meal.insulin_time_now": "Sent with time: Now",
      "meal.insulin_time_pre": "Sent with time: {time} ({min} min before meal)",
      "meal.insulin_placeholder": "e.g. 5.5",
      "meal.send_now": "Send now",
      "meal.sending": "⏳ Saving...",
      "meal.sent_btn": "✅ Sent",
      "meal.auto_send_hint": "⏳ Saving & sending {u} U automatically in 5s (or immediately on Done)...",
      "meal.linked_prebolus": "✅ Linked pre-bolus: {u} U{time}{ns}",
      "meal.synced_to_ns_dot": " • synced to Nightscout",
      "meal.sent_to_ns_toast": "Sent to Nightscout!",
      "meal.saved_local_toast": "Saved locally",
      "meal.sent_keepalive": "✅ Sent {u} U to Nightscout.",
      "meal.done_ready_ns": "✅ {msg} Meal & insulin complete.",
      "meal.done_ready_local": "⚠️ {msg} Meal & dose saved locally.",
      "meal.invalid_dose": "Enter a valid insulin dose",
      "meal.done_btn": "✓ Done / Clear for next meal",
      "meal.done_ok_btn": "✅ OK – Clear for next meal",

      // Tab 2: Chat
      "chat.title": "💬 Ask Efterklok (pre-meal)",
      "chat.empty_hint":
        "Ask about an upcoming dish or restaurant, or snap 📷 a nutrition label. Chat photos are temporary and never saved to your history.",
      "chat.prebolus_label": "💉 Pre-bolus now:",
      "chat.use_photo_in_meal": "⬆️ Use photo in New Meal",
      "chat.attach_photo_title": "Attach photo / nutrition label (never saved to history)",
      "chat.input_placeholder": "Ask a question or attach 📷 nutrition label...",
      "chat.temp_photo_hint": "Temporary chat photo (not saved to history)",
      "chat.max_photos": "Max {max} photos per chat message",
      "chat.photo_read_err": "Could not read photo: {msg}",
      "chat.attached_photo_label": "📷 Attached photo",
      "chat.analyzing_photo": "⏳ Analyzing photo & searching history...",
      "chat.searching": "⏳ Searching history...",
      "chat.moved_to_meal": "{n} photo{s} copied to New Meal — tap Analyze & Save when ready",
      "chat.meal_photos_full": "New Meal already has max {max} photos",
      "chat.followup_summary": "I just analyzed: {dish} – {c}g C, {f}g F, {p}g P (FPU {fpu}){comp}.",
      "chat.followup_placeholder": "Reply to the follow-up or ask more...",
      "chat.prebolus_saved_bubble": "💉 Pre-bolus {u} U saved ({time}){ns} — links automatically to your next meal photo.",
      "chat.prebolus_synced_ns": " & synced to Nightscout",
      "chat.prebolus_local": " locally",
      "chat.prebolus_toast": "Pre-bolus {u} U logged!",
      "chat.bg_now": "CGM now: {mmol}{arrow} ({age}m)",
      "chat.last_4h_ins": "💉 Last 4h: {u}U (-{min}m)",
      "chat.compare_overlay": "📊 Compare curves in overlay",
      "chat.show_curve": "📈 Show 5h curve{peak}",
      "chat.peak_lbl": " (peak {peak} mmol/L)",
      "chat.photo_history_tag": "[Attached photo / nutrition label]",

      // Tab 3: Activity
      "act.quick_title": "Quick-log activity",
      "act.start_time": "Start time",
      "act.time_chip": "Time",
      "act.duration": "Duration",
      "act.intensity": "Intensity",
      "act.intensity_low": "Low",
      "act.intensity_moderate": "Medium",
      "act.intensity_high": "High",
      "act.note_placeholder": "Note (e.g. Leg day, brisk walk)...",
      "act.save_btn": "➕ Save activity",
      "act.saved_toast": "Activity saved!",
      "act.recent_title": "Recent & planned activities (7 days)",
      "act.empty": "No activities logged in the last 7 days.",
      "act.watch_title": "⌚ Smartwatch & Health Connect",
      "act.watch_loading": "Loading health data...",
      "act.watch_empty": "No watch sync yet. Point HC Webhook or Tasker to <code>/api/health/webhook</code>.",
      "act.steps": "👟 {steps} steps{s2h}",
      "act.resting_hr": "❤️ Resting HR: {hr} bpm{delta}",
      "act.sleep": "😴 Sleep: {h} h",
      "act.latest_hr": "💓 HR: {hr} bpm",
      "act.last_sync": "Last sync: {time}",

      // Tab 4: History
      "hist.search_placeholder": "🔍 Search dish, place, or tag...",
      "hist.filter_all": "All",
      "hist.filter_deviations": "⚠️ Deviations",
      "hist.filter_activity": "🏋️ Exercise",
      "hist.filter_nearby": "📍 Nearby",
      "hist.clear_place_title": "Clear location filter",
      "hist.tod_all": "All times",
      "hist.tod_breakfast": "🌅 Breakfast",
      "hist.tod_lunch": "☀️ Lunch",
      "hist.tod_dinner": "🍽️ Dinner",
      "hist.tod_evening": "🌙 Evening",
      "hist.insights_btn": "🧠 Pattern Insights",
      "hist.insights_running": "⏳ Analyzing patterns...",
      "hist.insights_updated": "Pattern insights updated!",
      "hist.insights_cached_hint": "Cached {time} ({n} meals)",
      "hist.insights_title": "🧠 Pattern Insights ({n} meals)",
      "hist.insights_avg_tir": "{tir}% avg TIR",
      "hist.insights_refresh": "🔄 Refresh",
      "hist.insights_analyzed_at": "Analyzed {time}{tag}",
      "hist.insights_tag_cached": " (cached)",
      "hist.insights_tag_fresh": " (just now)",
      "hist.insights_show_patterns": "Show {n} detected patterns",
      "hist.nearby_banner": "📍 Meals within 150 m of {label}",
      "hist.nearby_your_pos": "your location",
      "hist.nearby_this_place": "this place",
      "hist.fetching_gps": "📍 Getting GPS location...",
      "hist.gps_failed": "Could not get position: {msg}",
      "hist.empty": "No meals matched the filter.",
      "hist.empty_nearby": "No saved meals found within 150 m of this location.",
      "hist.compare_title": "📈 Compare curves ({n}/5)",
      "hist.compare_abs": "Absolute",
      "hist.compare_delta": "Δ from t=0",
      "hist.compare_hint": "Select at least 1 more meal (up to 5) to overlay curves.",
      "hist.compare_btn": "📈 Compare",
      "hist.compare_selected": "✓ Selected",
      "hist.compare_max": "Max 5 meals can be compared at once",
      "hist.steps_5h": " • 👟 {steps} steps",
      "hist.place_saved": "Location saved",
      "hist.place_filter_title": "Show past meals from the same place (150 m)",
      "hist.name_place": "+ Name place",
      "hist.edit_place_title": "Name or rename restaurant/place",
      "hist.edit_place_prompt": "Restaurant or place name (leave empty to remove):",
      "hist.place_saved_toast": "📍 Place saved: {name}",
      "hist.place_removed_toast": "Place name removed",
      "hist.reeval_btn": "🔄 Re-evaluate",
      "hist.reeval_running": "⏳ Re-evaluating...",
      "hist.reeval_done": "Re-evaluation complete!",
      "hist.delete_meal": "Delete meal",
      "hist.delete_confirm": "Delete this meal and its photo?",
      "hist.load_err": "Could not load history: {msg}",

      // Tab 5: Corrections
      "corr.time_label": "Correction time",
      "corr.ex_title": "⬇️ Lower high BG – Exercise",
      "corr.pushups_100": "💪 100 push-ups",
      "corr.pushups_50": "💪 50 push-ups",
      "corr.walk_15": "🚶 Walk 15m",
      "corr.note_pushups": "Push-ups",
      "corr.note_walk": "Walk",
      "corr.note_correction": "Correction",
      "corr.note_fast_carbs": "Fast carbs",
      "corr.amount_placeholder": "Amount",
      "corr.custom_ex_placeholder": "Custom activity...",
      "corr.ins_title": "💉 Extra correction insulin",
      "corr.custom_dose_placeholder": "Custom",
      "corr.sync_ins_ns": "Sync extra insulin to Nightscout",
      "corr.carbs_title": "⬆️ Raise low BG – Candy / Fast Carbs",
      "corr.grams_placeholder": "Grams",
      "corr.carbs_note_placeholder": "e.g. Candy, Dextrose",
      "corr.sync_carbs_ns": "Sync fast carbs to Nightscout",
      "corr.recent_title": "Recent corrections (7 days)",
      "corr.empty": "No corrections logged in the last 7 days.",
      "corr.saved_toast": "{icon} Saved: {amt} {unit}{note}{ns}",
      "corr.ns_ok": " (synced → NS)",
      "corr.ns_fail": " (not synced)",
      "corr.ns_badge_ok": " • ✅ NS",
      "corr.ns_badge_local": " • Local",
      "corr.need_ex_amt": "Enter reps or minutes",
      "corr.need_ins_amt": "Enter insulin dose",
      "corr.need_carbs_amt": "Enter grams of carbs",
      "corr.pushups_short": "push-ups",

      // Manual eval sync
      "eval.running": "Syncing pending meals...",
      "eval.done": "Done! Evaluated: {ev}, AI photos: {rec}, Insulin: {ins}, Carbs/Corr: {extra}",
      "geo.unsupported": "Geolocation is not supported by this browser",
      "geo.denied": "Location permission denied",
    },

    sv: {
      // Login & Topbar
      "login.subtitle": "Ange din PIN-kod för att låsa upp appen på den här enheten.",
      "login.pin_placeholder": "PIN-kod",
      "login.unlock": "Lås upp",
      "login.disclaimer":
        "Ej en medicinteknisk produkt. AI-uppskattningar och historik utgör inte medicinsk rådgivning eller doseringsordination.",
      "topbar.live_bg_title": "Live CGM & IOB från Nightscout (klicka för att uppdatera)",
      "topbar.sync_title": "Synkronisera väntande måltider",
      "topbar.logout_title": "Logga ut",
      "topbar.lang_title": "Byt språk (SV / EN)",
      "topbar.refreshing_bg": "Uppdaterar blodsocker...",
      "topbar.stale_bg_title": "Gammal CGM-data ({age} min sedan) – klicka för att uppdatera",
      "topbar.live_bg_tooltip": "CGM {mmol} mmol/L ({age}m), IOB {iob}E, COB {cob}g",

      // Common
      "common.error": "Fel: {msg}",
      "common.not_logged_in": "Ej inloggad",
      "common.now": "Nu",
      "common.other": "Annan",
      "common.none": "Ingen",
      "common.save": "Spara",
      "common.clear": "Rensa",
      "common.send": "Skicka",
      "common.log": "Logga",
      "common.remove": "Ta bort",
      "common.unit_insulin": "E",
      "common.carbs_short": "K",
      "common.fat_short": "F",
      "common.protein_short": "P",

      // Status, Activity, Intensity, Speed
      "status.pending": "⏳ Väntar på analys",
      "status.in_range": "🟢 Bra gissning",
      "status.high_early": "🟠 Tidig topp",
      "status.late_rise": "🟡 Sen stegring",
      "status.low": "🔴 Låg",
      "status.rollercoaster": "🎢 Berg-och-dalbana",
      "status.incomplete_data": "⚪ Saknar CGM",
      "act.gym": "🏋️ Gym",
      "act.walk": "🚶 Promenad",
      "act.cycling": "🚴 Cykling",
      "act.running": "🏃 Löpning",
      "act.other": "⚡ Annan",
      "intensity.low": "lätt",
      "intensity.moderate": "medel",
      "intensity.high": "hård",
      "speed.fast": "Snabb",
      "speed.medium": "Medel",
      "speed.slow_fat_protein": "Långsam (fett/protein)",

      // Bottom Nav
      "nav.meal": "Ny måltid",
      "nav.chat": "Fråga",
      "nav.activity": "Aktivitet",
      "nav.correction": "Korrigering",
      "nav.history": "Historik",

      // Tab 1: New Meal
      "meal.pending_bolus": "💉 Väntande förbolus: {u} E ({time}){sync}",
      "meal.pending_bolus_local": " (lokal)",
      "meal.pending_bolus_dismiss_title": "Ta bort väntande förbolus",
      "meal.pending_bolus_dismissed": "Väntande förbolus borttagen",
      "meal.chat_ctx_banner": "💬 Chatt från Fråga följer med: \"{snippet}\"",
      "meal.chat_ctx_dismiss_title": "Ta inte med chattkontext i denna måltid",
      "meal.chat_ctx_excluded": "Chattkontext tas inte med för denna måltid (chatten finns kvar i Fråga)",
      "meal.take_photo": "📸 Ta foto",
      "meal.gallery": "🖼️ Galleri",
      "meal.remove_photo": "Ta bort bild",
      "meal.photo_count_more": "{count}/{max} bilder • du kan lägga till {left} till (t.ex. annan vinkel eller innehåll)",
      "meal.photo_count_full": "{max}/{max} bilder valda",
      "meal.max_photos": "Max {max} bilder per måltid",
      "meal.time_label": "Tid för måltid",
      "meal.photo_chip": "📸 Foto",
      "meal.upcoming_activity": "Kommande aktivitet (valfritt)",
      "meal.start_time": "Starttid",
      "meal.add_location": "📍 Lägg till plats (restaurangminne)",
      "meal.locating": "⏳ Hämtar GPS-position...",
      "meal.location_fetched": "📍 Plats hämtad!",
      "meal.location_failed": "Kunde inte hämta plats: {msg}",
      "meal.location_check_perm": "kontrollera GPS-behörighet",
      "meal.location_clear_title": "Ta bort GPS-plats för denna måltid",
      "meal.location_exif": "GPS från foto",
      "meal.location_geo": "Nuvarande position",
      "meal.location_status_known": "📍 {src} · {count} tidigare här",
      "meal.location_status": "📍 {src}",
      "meal.nearby_hint": "🍽️ Känd plats ({count} tidigare inom 150 m) – senast: {dish} ({badge}{ins})",
      "meal.place_placeholder": "Plats / restaurang (valfritt, t.ex. Pizzeria Napoli)...",
      "meal.note_placeholder": "Notering (t.ex. stor portion, efterrätt)...",
      "meal.analyze_save": "✨ Analysera & Spara",
      "meal.analyzing": "⏳ Analyserar...",
      "meal.saved_btn": "✅ Måltid sparad",
      "meal.saved_toast": "Måltid sparad!",
      "meal.carbs": "Kolhydrater",
      "meal.fat": "Fett",
      "meal.protein": "Protein",
      "meal.fpu_warn": "🐢 {fpu} FPU (fett + protein) – risk för sen stegring",
      "meal.fpu_low": "FPU: {fpu} (låg fett/protein-påverkan)",
      "meal.advice_title": "⚠️ Minne & Beslutsstöd",
      "meal.advice_empty": "Inga tidigare fällor hittades.",
      "meal.followup_chat": "💬 Svara / följ upp i chatten →",
      "meal.compare_similar": "📊 Jämför liknande kurvor",
      "meal.hide_overlay": "✕ Dölj overlay",
      "meal.same_place": "Samma plats",
      "meal.gps_saved": "📍 GPS-plats sparad",
      "meal.log_insulin_label": "💉 Logga tagen dos till Nightscout (xDrip+)",
      "meal.insulin_time_now": "Skickas med tid: Nu",
      "meal.insulin_time_pre": "Skickas med tid: {time} ({min} min före måltid)",
      "meal.insulin_placeholder": "t.ex. 5.5",
      "meal.send_now": "Skicka nu",
      "meal.sending": "⏳ Sparar...",
      "meal.sent_btn": "✅ Skickat",
      "meal.auto_send_hint": "⏳ Sparar & skickar {u} E automatiskt om 5s (eller direkt vid Klar)...",
      "meal.linked_prebolus": "✅ Kopplad förbolus: {u} E{time}{ns}",
      "meal.synced_to_ns_dot": " • synkad till Nightscout",
      "meal.sent_to_ns_toast": "Skickat till Nightscout!",
      "meal.saved_local_toast": "Sparat lokalt",
      "meal.sent_keepalive": "✅ Skickade {u} E till Nightscout.",
      "meal.done_ready_ns": "✅ {msg} Måltid & insulin är klara.",
      "meal.done_ready_local": "⚠️ {msg} Måltid & dos sparade lokalt.",
      "meal.invalid_dose": "Ange en giltig insulindos",
      "meal.done_btn": "✓ Klar / Rensa för ny måltid",
      "meal.done_ok_btn": "✅ OK – Rensa för ny måltid",

      // Tab 2: Chat
      "chat.title": "💬 Fråga Efterklok (inför måltid)",
      "chat.empty_hint":
        "Fråga om en kommande rätt, restaurang eller fota 📷 en näringsdeklaration. Chattbilder är tillfälliga och sparas aldrig i din historik.",
      "chat.prebolus_label": "💉 Förbolus nu:",
      "chat.use_photo_in_meal": "⬆️ Använd bild i Ny måltid",
      "chat.attach_photo_title": "Bifoga foto / näringsdeklaration (sparas ej i historiken)",
      "chat.input_placeholder": "Fråga eller bifoga 📷 näringsdeklaration...",
      "chat.temp_photo_hint": "Tillfällig chattbild (sparas ej i historik)",
      "chat.max_photos": "Max {max} bilder per chattfråga",
      "chat.photo_read_err": "Kunde inte läsa bild: {msg}",
      "chat.attached_photo_label": "📷 Bifogad bild",
      "chat.analyzing_photo": "⏳ Analyserar bild & söker i historiken...",
      "chat.searching": "⏳ Söker i historiken...",
      "chat.moved_to_meal": "{n} bild{s} kopierad till Ny måltid – klicka Analysera & Spara när du vill logga",
      "chat.meal_photos_full": "Ny måltid har redan max {max} bilder",
      "chat.followup_summary": "Jag analyserade nyss: {dish} – {c}g K, {f}g F, {p}g P (FPU {fpu}){comp}.",
      "chat.followup_placeholder": "Svara på följdfrågan eller fråga om dosen...",
      "chat.prebolus_saved_bubble": "💉 Förbolus {u} E sparad ({time}){ns} – kopplas automatiskt till nästa måltidsfoto.",
      "chat.prebolus_synced_ns": " & synkad till Nightscout",
      "chat.prebolus_local": " lokalt",
      "chat.prebolus_toast": "Förbolus {u} E loggad!",
      "chat.bg_now": "CGM just nu: {mmol}{arrow} ({age}m)",
      "chat.last_4h_ins": "💉 Senaste 4h: {u}E (-{min}m)",
      "chat.compare_overlay": "📊 Jämför kurvor i overlay",
      "chat.show_curve": "📈 Visa 5h-kurva{peak}",
      "chat.peak_lbl": " (topp {peak} mmol/L)",
      "chat.photo_history_tag": "[Bifogade bild / näringsdeklaration]",

      // Tab 3: Activity
      "act.quick_title": "Snabblogga aktivitet",
      "act.start_time": "Starttid",
      "act.time_chip": "Tid",
      "act.duration": "Längd",
      "act.intensity": "Intensitet",
      "act.intensity_low": "Låg",
      "act.intensity_moderate": "Medel",
      "act.intensity_high": "Hög",
      "act.note_placeholder": "Notering (t.ex. Benpass, rask takt)...",
      "act.save_btn": "➕ Spara aktivitet",
      "act.saved_toast": "Aktivitet sparad!",
      "act.recent_title": "Senaste & planerade aktiviteter (7 dagar)",
      "act.empty": "Inga aktiviteter loggade senaste 7 dagarna.",
      "act.watch_title": "⌚ Klocka & Health Connect",
      "act.watch_loading": "Laddar hälsodata...",
      "act.watch_empty": "Ingen klocksynk ännu. Peka HC Webhook eller Tasker mot <code>/api/health/webhook</code>.",
      "act.steps": "👟 {steps} steg{s2h}",
      "act.resting_hr": "❤️ Vilopuls: {hr} bpm{delta}",
      "act.sleep": "😴 Sömn: {h} h",
      "act.latest_hr": "💓 Puls: {hr} bpm",
      "act.last_sync": "Senaste synk: {time}",

      // Tab 4: History
      "hist.search_placeholder": "🔍 Sök maträtt, plats eller tagg...",
      "hist.filter_all": "Alla",
      "hist.filter_deviations": "⚠️ Avvikelser",
      "hist.filter_activity": "🏋️ Träning",
      "hist.filter_nearby": "📍 Härifrån",
      "hist.clear_place_title": "Rensa platsfilter",
      "hist.tod_all": "Alla tider",
      "hist.tod_breakfast": "🌅 Frukost",
      "hist.tod_lunch": "☀️ Lunch",
      "hist.tod_dinner": "🍽️ Middag",
      "hist.tod_evening": "🌙 Kväll",
      "hist.insights_btn": "🧠 Mönsteranalys",
      "hist.insights_running": "⏳ Analyserar mönster...",
      "hist.insights_updated": "Mönsteranalys uppdaterad!",
      "hist.insights_cached_hint": "Cachad {time} ({n} måltider)",
      "hist.insights_title": "🧠 Doktorsläge ({n} måltider)",
      "hist.insights_avg_tir": "{tir}% snitt-TIR",
      "hist.insights_refresh": "🔄 Uppdatera",
      "hist.insights_analyzed_at": "Analyserad {time}{tag}",
      "hist.insights_tag_cached": " (cachad)",
      "hist.insights_tag_fresh": " (nyss)",
      "hist.insights_show_patterns": "Visa {n} upptäckta mönster",
      "hist.nearby_banner": "📍 Måltider inom 150 m från {label}",
      "hist.nearby_your_pos": "din position",
      "hist.nearby_this_place": "denna plats",
      "hist.fetching_gps": "📍 Hämtar GPS-position...",
      "hist.gps_failed": "Kunde inte hämta position: {msg}",
      "hist.empty": "Inga måltider matchade filtret.",
      "hist.empty_nearby": "Inga sparade måltider hittades inom 150 m från den här platsen.",
      "hist.compare_title": "📈 Jämför kurvor ({n}/5)",
      "hist.compare_abs": "Absolut",
      "hist.compare_delta": "Δ från t=0",
      "hist.compare_hint": "Välj minst 1 måltid till (upp till 5) för att jämföra kurvorna i overlay.",
      "hist.compare_btn": "📈 Jämför",
      "hist.compare_selected": "✓ Vald",
      "hist.compare_max": "Max 5 måltider kan jämföras samtidigt",
      "hist.steps_5h": " • 👟 {steps} steg",
      "hist.place_saved": "Plats sparad",
      "hist.place_filter_title": "Visa tidigare måltider från samma plats (150 m)",
      "hist.name_place": "+ Namnge plats",
      "hist.edit_place_title": "Namnge eller ändra restaurang/plats",
      "hist.edit_place_prompt": "Namn på restaurang eller plats (lämna tomt för att ta bort):",
      "hist.place_saved_toast": "📍 Plats sparad: {name}",
      "hist.place_removed_toast": "Platsnamn borttaget",
      "hist.reeval_btn": "🔄 Analysera om",
      "hist.reeval_running": "⏳ Analyserar om...",
      "hist.reeval_done": "Omvärdering klar!",
      "hist.delete_meal": "Ta bort måltid",
      "hist.delete_confirm": "Ta bort denna måltid och dess bild?",
      "hist.load_err": "Kunde inte hämta historik: {msg}",

      // Tab 5: Corrections
      "corr.time_label": "Tidpunkt för korrigering",
      "corr.ex_title": "⬇️ Sänka högt BS – Motion",
      "corr.pushups_100": "💪 100 armhävningar",
      "corr.pushups_50": "💪 50 armhävningar",
      "corr.walk_15": "🚶 Promenad 15m",
      "corr.note_pushups": "Armhävningar",
      "corr.note_walk": "Promenad",
      "corr.note_correction": "Korrigering",
      "corr.note_fast_carbs": "Snabba kolhydrater",
      "corr.amount_placeholder": "Antal",
      "corr.custom_ex_placeholder": "Egen aktivitet...",
      "corr.ins_title": "💉 Extra korrigeringsinsulin",
      "corr.custom_dose_placeholder": "Egen dos",
      "corr.sync_ins_ns": "Synka extra insulin till Nightscout",
      "corr.carbs_title": "⬆️ Höja lågt BS – Godis / Snabba KH",
      "corr.grams_placeholder": "Gram",
      "corr.carbs_note_placeholder": "t.ex. Godis, Dextro",
      "corr.sync_carbs_ns": "Synka snabba kolhydrater till Nightscout",
      "corr.recent_title": "Senaste korrigeringar (7 dagar)",
      "corr.empty": "Inga korrigeringar loggade senaste 7 dagarna.",
      "corr.saved_toast": "{icon} Sparat: {amt} {unit}{note}{ns}",
      "corr.ns_ok": " (synkad → NS)",
      "corr.ns_fail": " (ej nått NS)",
      "corr.ns_badge_ok": " • ✅ NS",
      "corr.ns_badge_local": " • Lokal",
      "corr.need_ex_amt": "Ange antal eller minuter",
      "corr.need_ins_amt": "Ange insulindos",
      "corr.need_carbs_amt": "Ange gram kolhydrater",
      "corr.pushups_short": "armh.",

      // Manual eval sync
      "eval.running": "Synkroniserar väntande måltider...",
      "eval.done": "Klar! Utvärderade: {ev}, AI-bilder: {rec}, Insulin: {ins}, KH/Korr: {extra}",
      "geo.unsupported": "GPS stöds inte av webbläsaren",
      "geo.denied": "Platsåtkomst nekad",
    },
  };

  function normalizeLang(raw) {
    return String(raw || "").toLowerCase().startsWith("sv") ? "sv" : "en";
  }

  function readStoredLang() {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (saved === "en" || saved === "sv") return saved;
    } catch (_) {}
    return null;
  }

  let currentLang = readStoredLang() || "en";

  function t(key, vars) {
    const table = DICT[currentLang] || DICT.en;
    let str = table[key] != null ? table[key] : (DICT.en[key] != null ? DICT.en[key] : key);
    if (vars) {
      for (const [k, v] of Object.entries(vars)) {
        str = str.replaceAll(`{${k}}`, String(v ?? ""));
      }
    }
    return str;
  }

  function applyTranslations(root = document) {
    document.documentElement.lang = currentLang;
    root.querySelectorAll("[data-i18n]").forEach((el) => {
      const key = el.dataset.i18n;
      if (key) el.textContent = t(key);
    });
    root.querySelectorAll("[data-i18n-placeholder]").forEach((el) => {
      const key = el.dataset.i18nPlaceholder;
      if (key) el.setAttribute("placeholder", t(key));
    });
    root.querySelectorAll("[data-i18n-title]").forEach((el) => {
      const key = el.dataset.i18nTitle;
      if (key) el.setAttribute("title", t(key));
    });
    root.querySelectorAll("[data-i18n-note]").forEach((el) => {
      const key = el.dataset.i18nNote;
      if (key) el.dataset.note = t(key);
    });

    const toggleLabel = currentLang.toUpperCase();
    const topbarBtn = document.getElementById("btn-lang-toggle");
    if (topbarBtn) topbarBtn.textContent = toggleLabel;
    const loginBtn = document.getElementById("btn-login-lang");
    if (loginBtn) loginBtn.textContent = `🌐 ${toggleLabel}`;
  }

  function setLang(lang, { persist = true } = {}) {
    currentLang = normalizeLang(lang);
    if (persist) {
      try {
        localStorage.setItem(STORAGE_KEY, currentLang);
      } catch (_) {}
    }
    applyTranslations(document);
    return currentLang;
  }

  function initFromServerLocale(serverLocale) {
    if (!readStoredLang() && serverLocale) {
      setLang(serverLocale, { persist: false });
    } else {
      applyTranslations(document);
    }
  }

  window.EfterklokI18n = {
    DICT,
    t,
    getLang: () => currentLang,
    hasStoredLang: () => readStoredLang() !== null,
    localeTag: () => (currentLang === "sv" ? "sv-SE" : "en-GB"),
    unitInsulin: () => t("common.unit_insulin"),
    statusLabel: (s) => t(`status.${s}`) !== `status.${s}` ? t(`status.${s}`) : s,
    activityLabel: (a) => t(`act.${a}`) !== `act.${a}` ? t(`act.${a}`) : a,
    intensityLabel: (i) => t(`intensity.${i}`) !== `intensity.${i}` ? t(`intensity.${i}`) : i,
    speedLabel: (sp) => t(`speed.${sp}`) !== `speed.${sp}` ? t(`speed.${sp}`) : sp,
    setLang,
    toggleLang: () => setLang(currentLang === "sv" ? "en" : "sv", { persist: true }),
    initFromServerLocale,
    applyTranslations,
  };
})();
