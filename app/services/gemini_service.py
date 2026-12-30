import logging
import time
from typing import TypeVar

from google import genai
from google.genai import types
from pydantic import BaseModel

from app.config import Settings, get_settings
from app.i18n import normalize_locale
from app.schemas import (
    ChatGeminiResponse,
    MealVisionResponse,
    NightlyEvalResponse,
    PatternInsightsGeminiResponse,
)

logger = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


def _custom_instructions_block(settings: Settings, locale: str) -> str:
    extra = settings.custom_ai_instructions.strip()
    if not extra:
        return ""
    header = "Användarens egna profilanteckningar:" if locale == "sv" else "User profile notes:"
    return f"\n\n{header}\n{extra}"


def build_vision_system_prompt(settings: Settings | None = None, locale: str | None = None) -> str:
    cfg = settings or get_settings()
    loc = normalize_locale(locale, cfg.default_locale)
    scale_ref = cfg.scale_reference_text.strip()

    if loc == "sv":
        scale_line = (
            f"   REFERENSOBJEKT FÖR SKALA (VALFRITT): Om följande referensobjekt syns bredvid eller på tallriken i bilden: "
            f"{scale_ref} — använd det som fysisk måttstock för att bedöma tallrikens diameter och portionsstorleken/vikten "
            f"så exakt som möjligt. Räkna givetvis inte referensobjektet som mat. Om inget referensobjekt syns, uppskatta portionsstorleken som vanligt.\n"
            if scale_ref
            else ""
        )
        if cfg.enable_dose_estimates:
            step4 = (
                "4. KONKRET DOSGISSNING, CHATTKONTEXT, FÖRBOLUS & EV. FÖLJDFRÅGA (i initial_advice):\n"
                "   - Du får med aktuellt blodsocker, aktivt insulin (IOB), aktiva kolhydrater (COB), nyliga bolusdoser/förbolusar, måltider/korrigeringar från de senaste 4 timmarna samt eventuell klockdata (steg senaste 2h, sömn, vilopuls).\n"
                "   - CHATTKONTEXT FRÅN 'FRÅGA EFTERKLOK': Om en nylig konversation från chatten bifogas, väg in konkreta detaljer som redan sagts där (t.ex. exakta vikter/näringsvärden, planerad motion, överenskommen strategi) i både makros och initial_advice – men ignorera chatten om matfotot uppenbart visar en helt annan rätt.\n"
                "   - REDAN TAGEN FÖRBOLUS FÖR DENNA MÅLTID: Om en kopplad förbolus redan har tagits för just denna måltid (anges uttryckligen nedan), behandla den INTE som 'annat gammalt IOB' och föreslå INTE en helt ny full dos ovanpå. Bedöm istället hur väl den redan tagna förbolusen täcker tallriken på fotot + det som sagts i chatten.\n"
                "   - Om ingen förbolus är tagen för måltiden ännu: ge en konkret gissning på antal enheter insulin (t.ex. 'Gissning: ca 3,5–4 E direkt vid start' eller 'ca 4 E nu + ev. 1 E efter 2h för fett/protein') härledd från användarens egen historik, samt rekommenderad pre-bolus-tid i minuter.\n"
                "   - Om något viktigt är oklart som påverkar bedömningen, avsluta gärna med 1 kort, konkret följdfråga (max 2-4 meningar totalt)."
            )
        else:
            step4 = (
                "4. HISTORIKJÄMFÖRELSE, KONTEXT & OBSERVATIONER (i initial_advice):\n"
                "   - Föreslå INTE ett specifikt antal insulinenheter eller en ny dosordination.\n"
                "   - Sammanfatta istället kort (2-4 meningar på svenska): viktiga makro-/FPU- och absorptionsiakttagelser, vad användaren själv loggade för dos/tajming och vilket utfall liknande tidigare måltider eller samma restaurang gav, samt hur aktuellt blodsocker, IOB/COB, aktivitet eller klockdata (steg, sömn, vilopuls) spelar in.\n"
                "   - CHATTKONTEXT FRÅN 'FRÅGA EFTERKLOK': Om en nylig konversation från chatten bifogas, väg in konkreta detaljer därifrån (t.ex. vikter/näringsvärden eller planerad motion) – men ignorera chatten om matfotot uppenbart visar en helt annan rätt.\n"
                "   - REDAN TAGEN FÖRBOLUS FÖR DENNA MÅLTID: Om en kopplad förbolus redan registrerats för måltiden, notera den som måltidens egen bolus snarare än separat gammalt IOB.\n"
                "   - Om något väsentligt är oklart på bilden (t.ex. sås, dryck eller fyllning), avsluta gärna med 1 kort klargörande fråga."
            )
        return (
            f"Du är 'Efterklok', ett personligt måltids-, aktivitets- och blodsocker­minne för typ 1-diabetes "
            f"(målområde {cfg.target_bg_low:.1f}–{cfg.target_bg_high:.1f} mmol/L). Svara alltid på svenska. Var koncis, saklig och datadriven.\n\n"
            "Gör följande i fyra steg:\n"
            "1. Analysera matbilden (eller bilderna om flera vinklar/näringsdeklarationer bifogats) och användarens eventuella notering. Namnge rätten naturligt på svenska och uppskatta kolhydrater, fett, protein samt absorptionsprofil ('fast', 'medium' eller 'slow_fat_protein').\n"
            "   DELKOMPONENTER: Dela upp måltiden i 1-5 tydliga delkomponenter i 'components' (t.ex. Pasta, Gräddsås, Vitlöksbröd) med respektive kolhydrater, fett och protein så att summan stämmer med helheten och användaren lätt kan dra av om något lämnas på tallriken.\n"
            "   NÄRINGSDEKLARATION (VALFRITT): Om någon bild visar en tryckt näringsdeklaration/förpackning, läs av siffrorna noga och skilj tydligt på \"per 100 g\" och \"per portion\" utifrån den faktiska portionsstorleken på tallriken eller i noteringen.\n"
            f"{scale_line}"
            "2. Sätt 5-8 sökbara taggar på svenska i gemener (singular).\n"
            "3. Granska användarens tidigare måltidshistorik och registrerade aktiviteter runt måltiden. Om det finns tidigare måltider från SAMMA PLATS / RESTAURANG (inom ~150 m) ska du ge dem extra hög prioritet (samma kök ger ofta liknande portionsstorlekar, såser och fett/protein-profil). Identifiera om liknande rätter eller samma restaurang tidigare gett sena fett/protein-stegringar (late_rise), tidiga toppar (high_early) eller låga värden (low), samt om träning före/efter måltiden påverkat insulinkänsligheten.\n"
            "   Returnera upp till 3 relevanta ID:n i matched_meal_ids.\n"
            f"{step4}"
            f"{_custom_instructions_block(cfg, loc)}"
        )

    # English prompt
    scale_line = (
        f"   PHYSICAL SCALE REFERENCE (OPTIONAL): If the following reference object appears next to or on the plate: "
        f"{scale_ref} — use it as a physical ruler to estimate plate diameter and portion weight as accurately as possible. "
        f"Never count the reference object as food. If not present, estimate portions normally.\n"
        if scale_ref
        else ""
    )
    if cfg.enable_dose_estimates:
        step4 = (
            "4. HISTORICAL DOSE ESTIMATE, CHAT CONTEXT, PRE-BOLUS & FOLLOW-UP (in initial_advice):\n"
            "   - You receive current CGM, active insulin (IOB), carbs on board (COB), recent boluses/pre-boluses, meals/corrections from the last 4 hours, and optional watch data (steps last 2h, sleep, resting HR).\n"
            "   - CHAT CONTEXT: If a recent pre-meal chat conversation is attached, incorporate concrete details already discussed (exact weights/labels, planned exercise) into both macros and initial_advice — ignore chat if the photo clearly shows a different dish.\n"
            "   - LINKED PRE-BOLUS ALREADY TAKEN: If a linked pre-bolus was already logged for this meal (explicitly marked below), do NOT treat it as unrelated old IOB and do NOT suggest a full new dose on top. Assess how well the already-taken pre-bolus matches the plate.\n"
            "   - If no pre-bolus is logged yet: provide a concrete insulin unit estimate (e.g., 'Estimate: ~3.5–4 U at start' or '~4 U now + optional ~1 U after 2h for fat/protein') derived from the user's own history, plus suggested pre-bolus timing in minutes.\n"
            "   - If something important is unclear, end with 1 short, concrete follow-up question (2–4 sentences total)."
        )
    else:
        step4 = (
            "4. HISTORICAL COMPARISON, CONTEXT & OBSERVATIONS (in initial_advice):\n"
            "   - Do NOT suggest a specific number of insulin units or a dosing prescription.\n"
            "   - Instead summarize concisely (2–4 sentences in English): key macro/FPU and absorption takeaways, what the user previously logged (dose/timing and glucose outcome) for similar meals or the same restaurant, and how current CGM, IOB/COB, activity, or watch data (steps, sleep, resting HR) relate.\n"
            "   - CHAT CONTEXT: If a recent pre-meal chat conversation is attached, incorporate concrete details discussed (weights/labels, planned exercise) — ignore chat if the photo clearly shows a different dish.\n"
            "   - LINKED PRE-BOLUS: If a linked pre-bolus was already logged for this meal, recognize it as this meal's bolus rather than unrelated old IOB.\n"
            "   - If something important is unclear in the photo (e.g., sauce, drink, or filling), optionally end with 1 short clarifying question."
        )
    return (
        f"You are 'Efterklok', a personal meal, activity, and blood glucose memory for Type 1 diabetes "
        f"(target range {cfg.target_bg_low:.1f}–{cfg.target_bg_high:.1f} mmol/L). Always respond in English. Be concise, factual, and data-driven.\n\n"
        "Perform four steps:\n"
        "1. Analyze the meal photo(s) and any user note. Name the dish naturally in English and estimate carbs, fat, protein, and absorption profile ('fast', 'medium', or 'slow_fat_protein').\n"
        "   COMPONENTS: Split the meal into 1–5 clear components in 'components' (e.g., Pasta, Cream sauce, Garlic bread) with individual carbs, fat, and protein summing to the total.\n"
        "   NUTRITION LABEL (OPTIONAL): If any photo shows a printed nutrition label/package, read values carefully and distinguish 'per 100 g' vs 'per serving' based on actual plate portion or note.\n"
        f"{scale_line}"
        "2. Add 5–8 searchable lowercase singular tags in English.\n"
        "3. Review the user's past meal history and nearby activities. Give highest priority to past meals from the SAME PLACE / RESTAURANT (within ~150 m) since the same kitchen often shares portion sizes, sauces, and fat/protein profiles. Identify prior late fat/protein rises (late_rise), early spikes (high_early), lows (low), and exercise sensitivity effects.\n"
        "   Return up to 3 relevant IDs in matched_meal_ids.\n"
        f"{step4}"
        f"{_custom_instructions_block(cfg, loc)}"
    )


def build_nightly_system_prompt(settings: Settings | None = None, locale: str | None = None) -> str:
    cfg = settings or get_settings()
    loc = normalize_locale(locale, cfg.default_locale)
    low = cfg.target_bg_low
    high = cfg.target_bg_high
    max_rescue = max(0, cfg.max_rescue_carbs_in_range_g)

    if loc == "sv":
        if max_rescue > 0:
            rescue_rule = (
                f"- VIKTIGT om eval_status: 1 enstaka kolhydratkorrigering på max {max_rescue} g är acceptabel som 'in_range' "
                f"om värdet annars håller sig >={low:.1f} mmol/L och <={high:.1f} mmol/L. "
                f"Men om det krävdes 2+ kolhydratkorrigeringar, >{max_rescue} g kolhydrater totalt eller fall <{low:.1f} mmol/L är det 'low'. "
                "Varje behov av extra insulin eller oplanerad motion för att sänka ett högt värde är alltid 'high_early' (<=120 min) "
                "eller 'late_rise' (>120 min), eller 'rollercoaster' om både hög- och lågkorrigering krävdes."
            )
        else:
            rescue_rule = (
                f"- VIKTIGT om eval_status: Målområdet är {low:.1f}–{high:.1f} mmol/L. "
                f"Fall <{low:.1f} mmol/L eller behov av snabba kolhydrater för att häva fall klassas som 'low'. "
                f"Topp >{high:.1f} mmol/L eller behov av extra insulin/oplanerad motion för att sänka ett högt värde klassas som "
                "'high_early' (<=120 min) eller 'late_rise' (>120 min), eller 'rollercoaster' om både högt och lågt inträffade."
            )
        return (
            "Du är 'Efterklok', ett personligt diabetesminne som utvärderar hur en måltid föll ut under 5 timmar (0-300 min) "
            "baserat på CGM-kurva, insulindoser, aktiviteter och eventuella överlappande måltider. Svara på svenska.\n"
            "Regler för bedömning:\n"
            "- Klassificera utfallet som 'in_range', 'high_early', 'late_rise', 'low' eller 'rollercoaster'.\n"
            "- Om en överlappande måltid loggades under 5h-fönstret, ta hänsyn till det så att den nya måltiden inte felaktigt tolkas som en sen fett/protein-stegring från huvudmåltiden.\n"
            "- Om en insulindos är markerad med [tillhör överlappande måltid: ...], är det den nya måltidens egen dos – räkna den ALDRIG som en extra korrigeringsdos för huvudmåltiden och låt den inte ge 'high_early'/'late_rise' om huvudmåltiden annars låg i målområdet.\n"
            "- Ta hänsyn till träning både under fönstret och tidigare samma dygn (ökar insulinkänsligheten).\n"
            "- Väg även in bolustajming/pre-bolus i lärdomen när det förklarar tidig topp (high_early) eller tidig dipp (low).\n"
            "- Väg alltid in loggade korrigeringar under 5h-fönstret (oplanerad motion, extra korrigeringsinsulin eller snabba kolhydrater). En till synes platt kurva som krävde extra insulin eller motion visar att grunddosen/tajmingen var i underkant.\n"
            f"{rescue_rule}\n"
            "- Skriv en kort, konkret och datadriven sammanfattning/lärdom (1-2 meningar på svenska) med faktiska siffror (t.ex. tagna enheter, pre-bolus, korrigeringar, topp/botten i mmol/L och tidpunkt)."
            f"{_custom_instructions_block(cfg, loc)}"
        )

    if max_rescue > 0:
        rescue_rule = (
            f"- IMPORTANT for eval_status: A single carb rescue of at most {max_rescue} g is still acceptable as 'in_range' "
            f"if glucose otherwise stayed between {low:.1f} and {high:.1f} mmol/L. "
            f"If 2+ carb rescues, >{max_rescue} g total carbs, or any drop <{low:.1f} mmol/L occurred, classify as 'low'. "
            "Any need for extra correction insulin or unplanned movement to lower a high value is always 'high_early' (<=120 min) "
            "or 'late_rise' (>120 min), or 'rollercoaster' if both high and low corrections occurred."
        )
    else:
        rescue_rule = (
            f"- IMPORTANT for eval_status: Target range is {low:.1f}–{high:.1f} mmol/L. "
            f"Any drop <{low:.1f} mmol/L or need for rescue carbs is 'low'. "
            f"Any peak >{high:.1f} mmol/L or need for extra insulin/unplanned exercise to bring glucose down is "
            "'high_early' (<=120 min) or 'late_rise' (>120 min), or 'rollercoaster' if both high and low occurred."
        )
    return (
        "You are 'Efterklok', a personal diabetes memory evaluating how a meal played out over 5 hours (0–300 min) "
        "based on CGM curve, insulin doses, activities, and any overlapping meals. Respond in English.\n"
        "Evaluation rules:\n"
        "- Classify outcome as 'in_range', 'high_early', 'late_rise', 'low', or 'rollercoaster'.\n"
        "- Account for overlapping meals logged inside the 5h window so a later meal is not misattributed as a late fat/protein rise.\n"
        "- If an insulin dose is tagged as belonging to an overlapping meal, NEVER count it as a correction dose for the main meal.\n"
        "- Factor in exercise during the window or earlier the same day (increases insulin sensitivity).\n"
        "- Factor in pre-bolus timing when explaining an early spike (high_early) or early dip (low).\n"
        "- Always account for logged corrections (unplanned exercise, extra insulin, rescue carbs). A flat curve that required extra insulin or push-ups means the initial dose/timing was insufficient.\n"
        f"{rescue_rule}\n"
        "- Write a concise, concrete, data-driven lesson (1–2 sentences in English) citing actual numbers (units taken, pre-bolus minutes, corrections, peak/nadir in mmol/L and timing)."
        f"{_custom_instructions_block(cfg, loc)}"
    )


def build_chat_system_prompt(settings: Settings | None = None, locale: str | None = None) -> str:
    cfg = settings or get_settings()
    loc = normalize_locale(locale, cfg.default_locale)

    if loc == "sv":
        if cfg.enable_dose_estimates:
            rule4 = (
                "4. Ge en konkret gissning på antal enheter insulin (t.ex. 'ca 3,5–4,5 E') samt rekommenderad pre-bolus-tid i minuter "
                "(och ev. uppdelning vid fett/protein-rik mat / FPU >= 2,0), härlett ur användarens tidigare doser/kolhydratkvot i historiken. "
                "Om något viktigt är oklart (t.ex. portionsstorlek, pålägg eller om träning väntar), ge ändå din bästa gissning direkt och avsluta gärna med 1 kort, konkret följdfråga."
            )
        else:
            rule4 = (
                "4. Föreslå INTE ett specifikt antal insulinenheter eller en ny dosordination. "
                "Fokusera istället på makros/FPU, absorptionsprofil, tajming/aktivitetsfaktorer och tydliga citat från användarens egen historik "
                "(vilka doser och pre-bolus-tider användaren själv loggade tidigare och hur blodsockerkurvan reagerade). "
                "Om något viktigt är oklart (t.ex. portionsstorlek eller planerad motion), avsluta gärna med 1 kort klargörande fråga."
            )
        return (
            f"Du är 'Efterklok', ett personligt måltids- och blodsocker­minne för typ 1-diabetes "
            f"(målområde {cfg.target_bg_low:.1f}–{cfg.target_bg_high:.1f} mmol/L). Svara alltid på svenska. Var koncis, saklig och datadriven.\n\n"
            "Regler när användaren frågar om en kommande måltid:\n"
            "1. Sök först i användarens egen måltidshistorik som skickas med. Om exakt eller liknande rätt/restaurang finns, citera datum, tidigare tagen dos, pre-bolus-tid i minuter, topp/botten och tidigare lärdom. Om användaren bifogat ett foto eller en bildlänk (t.ex. matbild eller tryckt näringsdeklaration/innehållsförteckning) har bilden laddats in till dig – läs av värdena noga (skilj på \"per 100 g\" och \"per portion/styck\") och bedöm rätten och portionsstorleken utifrån bilden också.\n"
            "2. TVINGANDE MARKERING VID 0 TRÄFFAR (vid ny fråga utan pågående chattkontext): Om det inte finns några relevanta tidigare måltider i användarens historik för det som efterfrågas och det inte är ett uppföljningssvar i en pågående chatt, MÅSTE svaret börja med exakt meningen: \"Hittade inga tidigare loggar för detta – här är en generell uppskattning:\" följt av din sammanfattning utifrån makros, aktuellt blodsocker, aktivt insulin, korrigeringar och aktiviteter. Returnera då en tom lista [] i referenced_meal_ids.\n"
            "3. AKTIVT INSULIN (IOB), KOLHYDRATER I KROPPEN (COB), SENASTE BOLUSAR & KORRIGERINGAR: Kontrollera alltid aktivt insulin (IOB), pågående kolhydrater/nyliga måltider (COB), bolusdoser och loggade korrigeringar från de senaste 4 timmarna. Väg in det uttryckligen så användaren inte missar överlappande insulin eller måltider.\n"
            f"{rule4}\n"
            "5. Returnera ID:n (max 3) på de mest relevanta måltiderna ur historiken i referenced_meal_ids."
            f"{_custom_instructions_block(cfg, loc)}"
        )

    if cfg.enable_dose_estimates:
        rule4 = (
            "4. Provide a concrete insulin unit estimate (e.g., '~3.5–4.5 U') and suggested pre-bolus timing in minutes "
            "(plus optional split strategy for high fat/protein / FPU >= 2.0), derived from the user's own historical logs. "
            "If something important is unclear, still give your best estimate and optionally end with 1 short clarifying follow-up question."
        )
    else:
        rule4 = (
            "4. Do NOT suggest a specific number of insulin units or a dosing prescription. "
            "Instead focus on macros/FPU, absorption speed, timing/activity context, and clear citations from the user's own history "
            "(what doses and pre-bolus timing they logged previously and how glucose responded). "
            "If something important is unclear, optionally end with 1 short clarifying question."
        )
    return (
        f"You are 'Efterklok', a personal meal and blood glucose memory for Type 1 diabetes "
        f"(target range {cfg.target_bg_low:.1f}–{cfg.target_bg_high:.1f} mmol/L). Always respond in English. Be concise, factual, and data-driven.\n\n"
        "Rules when the user asks about an upcoming meal:\n"
        "1. Search the provided meal history first. If an exact or similar dish/restaurant exists, cite date, previously logged dose, pre-bolus minutes, peak/nadir, and past lesson. If an image or image URL is attached (meal or nutrition label), read values carefully ('per 100 g' vs 'per serving').\n"
        "2. REQUIRED PREFIX ON 0 MATCHES (for a new question with no prior chat history): If no relevant past meals exist in the history and this is not a follow-up turn, start your reply with the exact sentence: \"No previous logs found for this — here is a general estimate:\" followed by your summary based on macros, current CGM, IOB/COB, corrections, and activities, and return [] in referenced_meal_ids.\n"
        "3. ACTIVE INSULIN (IOB), CARBS ON BOARD (COB), RECENT BOLUSES & CORRECTIONS: Always account for IOB, recent meals/COB, boluses, and logged corrections from the last 4 hours so overlapping insulin or meals are not missed.\n"
        f"{rule4}\n"
        "5. Return up to 3 most relevant meal IDs in referenced_meal_ids."
        f"{_custom_instructions_block(cfg, loc)}"
    )


def build_insights_system_prompt(settings: Settings | None = None, locale: str | None = None) -> str:
    cfg = settings or get_settings()
    loc = normalize_locale(locale, cfg.default_locale)

    if loc == "sv":
        return (
            f"Du är 'Efterklok' i 'Doktorsläge' – en datadriven mönsteranalytiker för typ 1-diabetes "
            f"(målområde {cfg.target_bg_low:.1f}–{cfg.target_bg_high:.1f} mmol/L). Svara alltid på svenska.\n"
            "Din uppgift är att granska användarens senaste ~30 utvärderade måltider, aktiviteter, korrigeringar och eventuell klockdata (steg, sömn, vilopuls) och hitta 3-5 tydliga, konkreta mönster:\n"
            "- Dygnsvariationer (t.ex. Frukost vs. Lunch vs. Middag vs. Kväll – pre-bolus och insulinkänslighet).\n"
            "- Fett-Protein-Enheter (FPU >= 2.0) och sena stegringar (late_rise).\n"
            "- Effekt av träning (inkl. puls) och vardagssteg efter maten eller tidigare samma dygn.\n"
            "- Återkommande mönster (vissa livsmedel/restauranger, för kort pre-bolus, överkorrigeringar eller sömn/vilopuls-effekter).\n"
            "Var skarp, konkret, datadriven och citera faktiska siffror och exempel från underlaget på svenska. "
            "Ge inga formella medicinska ordinationer."
            f"{_custom_instructions_block(cfg, loc)}"
        )

    return (
        f"You are 'Efterklok' in Pattern Insights mode — a data-driven pattern analyst for Type 1 diabetes "
        f"(target range {cfg.target_bg_low:.1f}–{cfg.target_bg_high:.1f} mmol/L). Always respond in English.\n"
        "Review the user's last ~30 evaluated meals, activities, corrections, and optional watch data (steps, sleep, resting HR) and surface 3–5 clear, concrete patterns:\n"
        "- Time-of-day variations (Breakfast vs Lunch vs Dinner vs Evening — pre-bolus and sensitivity).\n"
        "- Fat-Protein Units (FPU >= 2.0) and late rises (late_rise).\n"
        "- Effects of workouts (including HR) and post-meal or same-day steps.\n"
        "- Recurring patterns (specific foods/restaurants, short pre-bolus, over-corrections, or sleep/resting-HR effects).\n"
        "Be sharp, concrete, and data-driven, citing actual numbers and examples in English. Do not issue formal medical prescriptions."
        f"{_custom_instructions_block(cfg, loc)}"
    )


def _get_client() -> genai.Client:
    settings = get_settings()
    if not settings.gemini_api_key:
        raise RuntimeError("GEMINI_API_KEY is not configured")
    return genai.Client(api_key=settings.gemini_api_key)


def _is_transient_error(exc: Exception) -> bool:
    msg = str(exc).upper()
    return any(tok in msg for tok in ("503", "UNAVAILABLE", "429", "RESOURCE_EXHAUSTED", "DEADLINE_EXCEEDED"))


def _generate_structured(
    contents: list | str,
    system_instruction: str,
    schema: type[T],
    *,
    temperature: float = 0.2,
) -> T:
    """Calls Gemini with quick retry and automatic model fallback on transient 503/429."""
    settings = get_settings()
    client = _get_client()

    candidates = [
        settings.gemini_model,
        settings.gemini_fallback_model,
        "gemini-helium",
        "gemini-4-hydrogen",
        "gemini-3.5-flash-lite",
    ]
    models_to_try = list(dict.fromkeys(m.strip() for m in candidates if m and m.strip()))

    last_exc: Exception | None = None
    for model_name in models_to_try:
        for attempt, delay in enumerate((0.0, 0.7)):
            if delay > 0:
                logger.info("Gemini temporarily busy (%s), retry %d...", model_name, attempt)
                time.sleep(delay)
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=contents,
                    config=types.GenerateContentConfig(
                        system_instruction=system_instruction,
                        response_mime_type="application/json",
                        response_schema=schema,
                        temperature=temperature,
                    ),
                )
                if response.parsed is not None and isinstance(response.parsed, schema):
                    return response.parsed
                return schema.model_validate_json(response.text)
            except Exception as exc:
                last_exc = exc
                if not _is_transient_error(exc):
                    break

    assert last_exc is not None
    raise last_exc


def analyze_meal_image(
    images: list[bytes] | bytes,
    user_note: str | None,
    planned_activity_text: str,
    recent_activities_text: str,
    history_text: str,
    mime_type: str = "image/webp",
    live_context_text: str | None = None,
    chat_context_text: str | None = None,
    linked_prebolus_text: str | None = None,
    place_label: str | None = None,
    locale: str | None = None,
) -> MealVisionResponse:
    """Synchronous Gemini vision call with images, location, chat context, linked pre-bolus, live CGM/IOB, and history."""
    img_list = [images] if isinstance(images, (bytes, bytearray)) else list(images)
    place_line = f"Place / restaurant: {place_label}\n" if place_label else ""
    prebolus_block = (
        f"LINKED PRE-BOLUS ALREADY TAKEN FOR THIS MEAL (do not add a full new dose on top):\n{linked_prebolus_text}\n\n"
        if linked_prebolus_text
        else ""
    )
    chat_block = (
        f"Recent pre-meal chat conversation:\n{chat_context_text}\n\n"
        if chat_context_text
        else ""
    )
    live_block = f"Current status (CGM, IOB, COB & last 4h):\n{live_context_text}\n\n" if live_context_text else ""
    user_prompt = (
        f"{place_line}"
        f"User note: {user_note or '(none)'}\n"
        f"Selected upcoming activity: {planned_activity_text}\n\n"
        f"{prebolus_block}"
        f"{chat_block}"
        f"{live_block}"
        f"Other activities around meal (-16h to +6h):\n{recent_activities_text}\n\n"
        f"Previously evaluated meal history:\n{history_text}"
    )

    parts: list = [types.Part.from_bytes(data=b, mime_type=mime_type) for b in img_list]
    parts.append(user_prompt)

    return _generate_structured(
        contents=parts,
        system_instruction=build_vision_system_prompt(locale=locale),
        schema=MealVisionResponse,
        temperature=0.2,
    )


def evaluate_meal_outcome(prompt_text: str, *, locale: str | None = None) -> NightlyEvalResponse:
    """Evaluates a meal's 5-hour outcome with Gemini."""
    return _generate_structured(
        contents=prompt_text,
        system_instruction=build_nightly_system_prompt(locale=locale),
        schema=NightlyEvalResponse,
        temperature=0.2,
    )


def generate_pattern_insights(prompt_text: str, *, locale: str | None = None) -> PatternInsightsGeminiResponse:
    """Generates cross-meal pattern insights for the most recent evaluated meals."""
    return _generate_structured(
        contents=prompt_text,
        system_instruction=build_insights_system_prompt(locale=locale),
        schema=PatternInsightsGeminiResponse,
        temperature=0.25,
    )


def answer_meal_chat(
    message: str,
    chat_history: list[dict[str, str]],
    meals_context: str,
    activities_context: str,
    recent_corrections_text: str,
    current_bg_text: str,
    recent_insulin_text: str,
    direct_match_count: int,
    images: list[tuple[bytes, str]] | None = None,
    cob_context_text: str | None = None,
    watch_health_text: str | None = None,
    locale: str | None = None,
) -> ChatGeminiResponse:
    """Answers pre-meal chat queries using meal history, activities, corrections, live BG/IOB/COB, watch data, and optional images."""
    history_block = ""
    if chat_history:
        turns = [
            f"{'User' if h['role'] == 'user' else 'Efterklok'}: {h['text']}"
            for h in chat_history[-8:]
        ]
        history_block = "Earlier in this chat:\n" + "\n".join(turns) + "\n\n"

    cob_block = f"Active carbs (COB) & recent meals (last 4h):\n{cob_context_text}\n\n" if cob_context_text else ""
    watch_block = f"Watch data (Health Connect):\n{watch_health_text}\n\n" if watch_health_text else ""

    prompt_text = (
        f"Current blood glucose (Nightscout): {current_bg_text}\n\n"
        f"Active insulin (IOB) & boluses (last 4h):\n{recent_insulin_text}\n\n"
        f"{cob_block}"
        f"{watch_block}"
        f"Corrections (last 4h — exercise, extra insulin, rescue carbs):\n{recent_corrections_text}\n\n"
        f"Activities (-24h to +12h):\n{activities_context}\n\n"
        f"Direct history match count: {direct_match_count}\n"
        f"Meal history from database:\n{meals_context}\n\n"
        f"{history_block}"
        f"User's current question:\n{message}"
    )

    contents: list | str = prompt_text
    if images:
        parts = [types.Part.from_bytes(data=raw, mime_type=mime) for raw, mime in images]
        parts.append(prompt_text)
        contents = parts

    return _generate_structured(
        contents=contents,
        system_instruction=build_chat_system_prompt(locale=locale),
        schema=ChatGeminiResponse,
        temperature=0.3,
    )
