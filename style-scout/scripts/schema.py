"""What a board.json may contain, and what each purpose needs. One place, used by validation, rendering and export."""

S, N, B, L, HEXC = "text", "number", "true/false", "list of text", "colour like #A1B2C3"
PURPOSES = ("game", "app", "website", "home", "clothing", "image")
DIGITAL = ("app", "website")

# part -> ({field: type}, required fields). The first field is the row's name.
ROWS = {
    "pillars": ({"name": S, "means": S, "not": S}, ("name", "means", "not")),
    "signature": ({"sign": S, "shown": S}, ("sign", "shown", "basis")),
    "mix": ({"aspect": S, "from": S, "choice": S}, ("aspect", "from", "choice", "basis")),
    "motifs": ({"name": S, "use": S}, ("name", "use", "basis")),
    "principles": ({"aspect": S, "rule": S, "why": S}, ("aspect", "rule", "why", "basis")),
    "palette": ({"name": S, "hex": HEXC, "role": S, "share": N, "finish": S}, ("name", "hex", "role", "basis")),
    "materials": ({"name": S, "hex": HEXC, "roughness": N, "metallic": N, "wear": S, "finish": S, "tiling": S, "extra": S}, ("name", "hex", "wear", "basis")),
    "type": ({"role": S, "family": S, "fallback": S, "weight": N, "file": S, "file_weight": S, "sample": S, "why": S, "rejected": S}, ("role", "family", "sample", "why", "basis")),
    "studies": ({"image": S, "kind": S, "caption": S, "license": S}, ("image", "kind", "caption", "license")),
    "proof": ({"name": S, "file": S, "shows": S, "step": N, "mode": S, "platform": S, "states": B, "widths": "list of numbers", "height": N, "learned": S}, ("name", "file", "shows")),
    # digital
    "roles": ({"role": S, "light": S, "dark": S, "on": L, "min": N}, ("role",)),
    "scale": ({"name": S, "kind": S, "value": S, "use": S}, ("name", "kind", "value")),
    "text_styles": ({"name": S, "font": S, "size": S, "line": N, "weight": N, "tracking": S, "measure": S, "sample": S, "use": S, "ios": S}, ("name", "font", "size", "line", "use")),
    "components": ({"name": S, "look": S, "states": S, "avoid": S}, ("name", "look", "states")),
    "voice": ({"situation": S, "write": S, "not": S, "kind": S}, ("situation", "write")),
    "platform_notes": ({"topic": S, "ios": S, "android": S}, ("topic", "ios", "android", "basis")),
    "pages": ({"section": S, "job": S, "look": S, "volume": S}, ("section", "job", "look", "volume")),
    "content": ({"item": S, "exists": S, "supplier": S, "fallback": S}, ("item", "exists", "fallback")),
    "rivals": ({"name": S, "seen": S, "look": S, "action": S, "we": S}, ("name", "seen", "look", "we", "basis")),
    # game
    "zones": ({"name": S, "role": S, "feel": S, "landmark": S, "look": S, "sound": S}, ("name", "role", "feel", "landmark", "look")),
    "lighting": ({"state": S, "key": S, "contrast": S, "exposure": S, "atmosphere": S, "guides": S}, ("state", "key", "contrast", "atmosphere", "guides")),
    "readability": ({"element": S, "treatment": S, "test": S}, ("element", "treatment", "test")),
    "kit": ({"piece": S, "size": S, "snap": S, "pivot": S, "collision": S, "texture": S, "variations": S, "notes": S}, ("piece", "size", "snap", "texture", "variations")),
    "tech": ({"item": S, "value": S, "status": S, "owner": S}, ("item", "value", "status")),
    "acceptance": ({"check": S, "pass": S}, ("check", "pass")),
    # home
    "room": ({"item": S, "value": S, "status": S}, ("item", "value", "status")),
    "lights": ({"name": S, "layer": S, "place": S, "spec": S, "power": S}, ("name", "layer", "place", "spec", "power")),
    "shopping": ({"item": S, "spec": S, "number": N, "low": N, "high": N, "priority": N, "price": S, "shop": S, "url": S, "calculation": S,
                  "alternative": S, "delivery": S, "search": S, "have": B, "if_missing": B}, ("item",)),
    "steps": ({"step": S, "do": S, "effort": S, "notes": S}, ("step", "do", "effort")),
    "changeover": ({"move": S, "to": S, "minutes": N}, ("move", "to", "minutes")),
    # 3D work handed to a modelling skill
    "models": ({"name": S, "why": S, "status": S, "state": S, "size": S, "distance": S, "must_show": S, "materials": S, "moves": S, "parts": L, "states": S, "light": S, "budget": S, "deliver": S, "avoid": S, "signs": L, "uses": L, "image": S}, ("name", "why", "status", "must_show", "basis")),
    # people
    "clothing": ({"who": S, "role": S, "when": S, "silhouette": S, "garments": L, "outer": S, "fabric": S, "colour": S, "head": S, "shoes": S, "carries": S,
                  "wear": S, "difference": S, "avoid": S, "practical": S, "image": S}, ("who", "role", "silhouette", "garments", "fabric", "colour", "difference", "basis")),
    "breakdown": ({"who": S, "garment": S, "certainty": S, "from": S, "number": N, "fabric": S, "fastening": S, "washing": S, "lender": S, "alter": S, "low": N, "high": N, "price": S, "url": S, "notes": S}, ("who", "garment", "certainty", "fabric", "basis")),
    "seasons": ({"when": S, "change": S, "store": S}, ("when", "change")),
}
OTHER_DIRECTION = {"name": S, "idea": S, "mood": L, "anti_mood": L, "text_pairs": "list", "do": L, "dont": L, "plan": "object", "other_plans": "list", "walls": "list"}
BRIEF = {"request": S, "medium": S, "purpose": S, "stage": S, "audience": S, "assumptions": L, "open_questions": L, "budget": N, "currency": S,
         "mode": S, "platforms": L, "action": S, "people": L, "use": S, "seats": N}
BOARD = {"title": S, "lang": S, "brief": "object", "prior": "list", "prior_written": S, "directions": "list", "recommendation": S, "references": "list"}
PRIOR = {"guess": S, "verdict": S, "now": S, "basis": L, "decisive": B}
REFERENCE = {"id": S, "title": S, "creator": S, "year": S, "url": S, "read": S, "subject": S, "takeaway": S, "ignore": S, "image": S, "license": S}

CONCEPT = {
    "game": ("pillars", "signature", "palette", "principles", "studies"),
    "app": ("pillars", "palette", "roles", "type", "voice", "proof", "signature"),
    "website": ("pillars", "palette", "roles", "type", "voice", "proof", "signature"),
    "home": ("signature", "palette", "principles"),
    "clothing": ("pillars", "signature", "palette", "principles", "clothing", "studies"),
    "image": ("pillars", "signature", "palette", "principles", "studies"),
}
DEVELOP = {
    "game": ("zones", "lighting", "readability", "kit", "tech", "acceptance", "materials"),
    "app": ("principles", "scale", "text_styles", "components", "platform_notes"),
    "website": ("principles", "scale", "text_styles", "components", "pages", "content", "rivals"),
    "home": ("room", "plan", "walls", "lights", "shopping", "steps", "seasons", "materials"),
    "clothing": ("materials", "breakdown", "steps"),
    "image": (),
}
STUDY_KINDS = ("key", "plan", "section", "callout", "figure", "silhouette", "back", "room", "detail", "right", "wrong")
NEED_STUDIES = {"game": ("key", "plan", "section", "callout"), "clothing": ("figure", "silhouette")}
NEED_PROOF = {"app": 4, "website": 3}
IOS_STYLES = ("largeTitle", "title", "title2", "title3", "headline", "subheadline", "body", "callout", "footnote", "caption", "caption2")
PLATFORMS = ("ios", "android", "web", "desktop")
NEED_COUNT = {"app": {"components": 5, "voice": 4, "platform_notes": 4}, "website": {"components": 5, "voice": 4, "rivals": 3}, "game": {"zones": 3, "lighting": 2, "readability": 4, "kit": 4}}
ROLES = ("background", "surface", "text", "text-muted", "border", "action", "on-action", "focus", "danger")
PAIRS = {  # role -> (roles it is always placed on, minimum contrast)
    "text": (("background", "surface"), 4.5), "text-muted": (("background", "surface"), 4.5), "on-action": (("action",), 4.5),
    "danger": (("background", "surface"), 4.5), "focus": (("background", "surface"), 3.0), "action": (("background",), 3.0)}
SCALE_KINDS = ("space", "radius", "border", "duration", "breakpoint")

# Aspects with a fixed meaning may be written in either language; the script recognises and translates them.
ASPECTS = {
    "shape": ("Shape", "Vorm"), "scale": ("Scale", "Schaal"), "story": ("Story", "Verhaal"), "light": ("Light", "Licht"), "sound": ("Sound", "Geluid"),
    "density": ("Density", "Dichtheid"), "hierarchy": ("Hierarchy", "Rangorde"), "motion": ("Motion", "Beweging"), "icons": ("Icons", "Iconen"),
    "data": ("Data", "Gegevens"), "image style": ("Image style", "Beeldstijl"), "layout": ("Layout", "Indeling"), "performance": ("Performance", "Snelheid"),
    "storage": ("Storage", "Opbergen"), "maintenance": ("Maintenance", "Onderhoud"), "composition": ("Composition", "Compositie"), "people": ("People", "Mensen"),
    "texture": ("Texture", "Textuur"), "colour": ("Colour", "Kleur"), "space": ("Space", "Ruimte"), "silhouette": ("Silhouette", "Silhouet"), "rank": ("Rank and work", "Rang en werk"), "comfort": ("Comfort and movement", "Draagbaarheid"), "series": ("Series", "Reeks"), "material": ("Material", "Materiaal")}
NEED_ASPECTS = {"game": ("shape", "scale", "story", "light", "sound"), "app": ("density", "hierarchy", "motion", "icons", "data"),
                "website": ("image style", "layout", "motion", "performance"), "home": ("light", "sound", "storage", "maintenance"),
                "clothing": ("silhouette", "rank", "material", "comfort"),
                "image": ("composition", "light", "people")}

# Reading order. What comes after "|" is folded under "for the maker".
ORDER = {
    "game": "pillars signature mix zones readability lighting clothing models rules palette materials motifs | kit tech acceptance type lists",
    "app": "pillars mix signature voice rules motifs clothing lists | platform_notes states roles text_styles type scale palette components materials",
    "website": "pillars mix signature pages voice rules motifs clothing lists | content rivals states roles text_styles type scale palette components materials",
    "home": "signature plan changeover walls palette lights rules shopping steps seasons materials | clothing mix motifs models room type lists",
    "clothing": "pillars signature mix clothing palette materials rules steps breakdown shopping motifs lists | type",
    "image": "pillars signature mix motifs clothing models palette rules materials type lists |",
}

T = {  # key: (English, Dutch)
    "avoid": ("Never", "Nooit"), "palette": ("Colour", "Kleur"), "type": ("Typefaces", "Lettertypes"), "materials": ("Materials", "Materialen"),
    "rules": ("Rules", "Regels"), "list_do": ("Do", "Wel"), "list_dont": ("Don't", "Niet"), "sources": ("Sources", "Bronnen"),
    "inferred": ("own judgement", "eigen keuze"), "roughness": ("roughness", "ruwheid"), "metallic": ("metallic", "metaal"), "motifs": ("Motifs", "Motieven"),
    "signature": ("What makes it recognisable", "Waaraan je het herkent"), "mix": ("Who gives what", "Wie levert wat"),
    "recommendation": ("Recommendation", "Aanbeveling"), "assumptions": ("Assumptions", "Aannames"), "questions": ("Still to ask", "Nog te vragen"),
    "request": ("Request", "Vraag"), "audience": ("For", "Voor"), "prior": ("What the research changed", "Wat het onderzoek veranderde"),
    "prior_after": ("The first guesses were written down afterwards.", "De eerste ingevingen zijn achteraf opgeschreven."),
    "confirmed": ("Confirmed", "Bevestigd"), "changed": ("Changed", "Aangepast"), "dropped": ("Dropped", "Geschrapt"), "not found": ("Nothing found", "Niets gevonden"),
    "fallback": ("shown in a fallback font", "getoond in een vervangend lettertype"), "contrast_word": ("contrast", "contrast"), "low": ("too low", "te laag"),
    "grey": ("The key image in grey, and small: is the route still clear?", "Het hoofdbeeld in grijs en klein: is de route nog duidelijk?"),
    "pillars": ("Pillars", "Uitgangspunten"), "zones": ("Zones", "Zones"), "lighting": ("Light per moment", "Licht per moment"),
    "readability": ("What the player must see", "Wat de speler moet zien"), "kit": ("Building kit", "Bouwset"), "tech": ("Technical", "Techniek"),
    "acceptance": ("Accepted when", "Goedgekeurd als"), "components": ("Components", "Onderdelen"), "states": ("States", "Toestanden"),
    "pages": ("Page structure", "Opbouw van de pagina"), "voice": ("Wording", "Teksten"), "content": ("Content needed", "Benodigde inhoud"),
    "rivals": ("How others look, and we don't", "Hoe anderen eruitzien, en wij niet"), "room": ("The room", "De kamer"), "lights": ("Lamps", "Lampen"),
    "clothing": ("Clothing", "Kleding"), "silhouette": ("Silhouette", "Silhouet"), "garments": ("Wears, from outside in", "Draagt, van buiten naar binnen"), "fabric": ("Fabric", "Stof"),
    "colour": ("Colour", "Kleur"), "head": ("Hair and head", "Haar en hoofd"), "shoes": ("Shoes", "Schoenen"), "carries": ("Carries", "Draagt bij zich"), "wear": ("Wear", "Slijtage"),
    "difference": ("You know them by", "Je herkent ze aan"), "practical": ("In practice", "In de praktijk"), "when": ("When", "Wanneer"),
    "steps": ("Order of work", "Volgorde van werken"), "seasons": ("Through the year", "Door het jaar heen"), "roles": ("Colour roles", "Kleurrollen"),
    "scale": ("Sizes and timing", "Maten en tijden"), "text_styles": ("Text styles", "Tekststijlen"), "light_mode": ("light", "licht"), "dark_mode": ("dark", "donker"),
    "on": ("on", "op"), "plan": ("Floor plan", "Plattegrond"), "walls": ("The walls", "De wanden"), "shopping": ("Shopping list", "Inkooplijst"),
    "total": ("Everything, including *", "Alles, ook *"), "essential": ("Only the essentials (1), without the items marked *", "Alleen het nodige (1), zonder de dingen met *"), "keep": ("If you have or can borrow the items marked *", "Als je de dingen met * al hebt of kunt lenen"),
    "budget": ("Budget", "Budget"), "found": ("looked up", "opgezocht"), "estimate": ("estimate", "schatting"), "second-hand": ("second-hand", "tweedehands"),
    "found_share": ("{}% of what you buy new has a looked-up price, the rest is an estimate.", "{}% van wat je nieuw koopt heeft een opgezochte prijs, de rest is een schatting."),
    "reflect": ("reflects about {}% of the light", "weerkaatst ongeveer {}% van het licht"), "have": ("already there", "is er al"),
    "concept": ("Concept for discussion", "Concept om te bespreken"), "maker": ("For the maker: all values", "Voor de maker: alle waarden"),
    "board": ("Reference board", "Referentiebord"), "take": ("Take", "Neem over"), "ignore": ("Ignore", "Negeer"), "page": ("read", "gelezen"),
    "excerpt": ("only seen as an excerpt", "alleen als fragment gezien"), "supplied": ("supplied", "aangeleverd"), "learned": ("Learned", "Geleerd"),
    "clear": ("free space", "vrije ruimte"), "socket": ("socket", "stopcontact"), "ceiling": ("ceiling point", "plafondpunt"), "lamp": ("lamp", "lamp"), "tv": ("TV or internet", "tv of internet"),
    "measured": ("measured", "gemeten"), "assumed": ("assumed", "aangenomen"), "known": ("known", "bekend"), "open": ("open", "open"), "source": ("from a source", "uit een bron"),
    # field labels
    "means": ("Means", "Betekent"), "not": ("Not", "Niet"), "role": ("Role", "Rol"), "feel": ("Feeling", "Gevoel"), "landmark": ("Landmark", "Herkenningspunt"),
    "look": ("Look", "Uiterlijk"), "sound": ("Sound", "Geluid"), "key": ("Main light", "Hoofdlicht"), "contrast": ("Contrast", "Contrast"), "exposure": ("Exposure", "Belichting"),
    "atmosphere": ("Atmosphere", "Sfeer"), "guides": ("Guides the player to", "Leidt de speler naar"), "treatment": ("How it stands out", "Hoe het opvalt"),
    "test": ("Test", "Test"), "size": ("Size", "Maat"), "snap": ("Grid", "Raster"), "pivot": ("Pivot", "Draaipunt"), "collision": ("Collision", "Botsing"),
    "texture": ("Texture", "Textuur"), "variations": ("Variations", "Variaties"), "notes": ("Notes", "Opmerking"), "value": ("Value", "Waarde"),
    "status": ("Status", "Zekerheid"), "owner": ("Ask", "Vraag aan"), "pass": ("Passes when", "Goed als"), "job": ("Job", "Taak"), "volume": ("Loud or quiet", "Luid of stil"),
    "write": ("Write", "Schrijf"), "exists": ("Available", "Aanwezig"), "supplier": ("From", "Van wie"), "action": ("Their main button", "Hun hoofdknop"), "we": ("We", "Wij"),
    "layer": ("Purpose", "Waarvoor"), "place": ("Place", "Plek"), "spec": ("Choose", "Kies"), "power": ("Power from", "Stroom van"), "do": ("Do", "Doen"), "effort": ("Effort", "Moeite"),
    "change": ("Change", "Wissel"), "store": ("Store", "Berg op"), "number": ("Number", "Aantal"), "price": ("Price", "Prijs"), "priority": ("Priority", "Prioriteit"),
    "alternative": ("Or instead", "Of in plaats daarvan"), "delivery": ("Delivery", "Levering"), "search": ("Search second-hand for", "Zoek tweedehands op"),
    "platform_notes": ("Per platform", "Per platform"), "ios": ("iOS", "iOS"), "android": ("Android", "Android"), "seen": ("Seen as", "Gezien als"), "screenshot": ("screenshot", "schermafbeelding"),
    "changeover": ("From one use to the other", "Van het ene gebruik naar het andere"), "to": ("To", "Naar"), "minutes": ("Minutes", "Minuten"),
    "models": ("To be modelled in 3D", "In 3D te maken"), "why": ("Why it matters", "Waarom belangrijk"), "state": ("Condition", "Toestand"), "distance": ("Closest view", "Dichtste blik"), "must_show": ("Must show", "Moet laten zien"), "light": ("Light", "Licht"), "moves": ("Moves", "Beweegt"), "parts": ("Separate parts: pivot, axis, range", "Losse delen: draaipunt, as, bereik"), "deliver": ("Deliver as", "Leveren als"), "signs": ("This object carries", "Dit object draagt"), "key_image": ("Where it stands, in the key image", "Waar het staat, in het hoofdbeeld"), "unmeasured": ("Concept until measured: some sizes are assumed. Measure before you order.", "Concept tot er gemeten is: sommige maten zijn aangenomen. Meet na voor je bestelt."), "own work": ("own work", "eigen werk"),
    "real": ("exists", "bestaat"), "analogue": ("after dated examples", "naar gedateerde voorbeelden"), "invented": ("invented", "verzonnen"),
    "outer": ("Over it in the cold", "Erover bij kou"), "breakdown": ("Worksheets, one per person", "Werkbladen, een per persoon"), "garment": ("Garment", "Kledingstuk"), "certainty": ("Certainty", "Zekerheid"), "documented": ("documented", "aangetoond"), "plausible": ("plausible", "aannemelijk"),
    "from": ("Borrow, hire, buy, make or own", "Lenen, huren, kopen, maken of eigen"), "hire": ("hire", "huren"), "buy": ("buy", "kopen"), "make": ("make", "maken"), "borrow": ("borrow", "lenen"), "lender": ("Lender, back on", "Van wie, terug op"), "alter": ("May be altered", "Mag vermaakt worden"), "viewed": ("image looked at", "beeld bekeken"), "no_image": ("No dated image seen for this person", "Geen gedateerd beeld van deze persoon gezien"), "own": ("own", "eigen"), "fastening": ("Fastening", "Sluiting"), "washing": ("Washing", "Wassen"),
    "sizes": ("Sizes, measured over what is worn underneath", "Maten, gemeten over wat eronder gedragen wordt"), "size_list": ("height, chest, waist, hips, back length, arm, inside leg, head, shoe", "lengte, borst, taille, heupen, ruglengte, arm, binnenbeen, hoofd, schoen"),
    "view": ("The room in 3D, drawn from the plan", "De kamer in 3D, getekend uit de plattegrond"), "calculation": ("Calculated", "Berekend"), "unit": ("each", "per stuk"), "sum": ("sum", "samen"), "bought": ("bought", "gekocht"),
    "model_gap": ("This is the style, not a measured drawing. Look up dimensions yourself, give each its source, and keep guesses marked as guesses.", "Dit is de stijl, geen maattekening. Zoek de maten zelf op, geef elke maat een bron en houd schattingen herkenbaar als schatting."),
    "from_floor": ("cm from the floor", "cm van de vloer"), "view_note": ("Sizes and colours only, drawn from the plan; not the finished look.", "Alleen maten en kleuren, getekend uit de plattegrond; niet het eindbeeld."),
    "s_message": ("Message", "Melding"), "step": ("Step", "Stap"), "phone_desktop": ("phone and desktop", "telefoon en desktop"), "hero": ("The thought", "De gedachte"),
    "fallback_content": ("If missing", "Als het ontbreekt"),
    "s_default": ("Normal", "Normaal"), "s_pressed": ("Pressed", "Ingedrukt"), "s_focus": ("Focus", "Focus"), "s_disabled": ("Off", "Uit"), "s_loading": ("Busy", "Bezig"), "s_error": ("Error", "Fout"),
}


def labels(lang):
    return {k: v[1 if lang == "nl" else 0] for k, v in T.items()}


def aspect_key(text):
    low = str(text).strip().lower()
    return next((k for k, v in ASPECTS.items() if low in (k, v[0].lower(), v[1].lower())), None)


def aspect_label(text, lang):
    key = aspect_key(text)
    return ASPECTS[key][1 if lang == "nl" else 0] if key else text
