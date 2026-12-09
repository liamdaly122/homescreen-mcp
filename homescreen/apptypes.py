"""What type of app is this? Used to group apps into folders without asking a server.

Signals, strongest first:
1. The category the app declares about itself (LSApplicationCategoryType in its Info.plist),
   which the device reports with the installed-app list.
2. A table of well-known apps by bundle id (Apple's own apps declare no category).
   Corrections you make in the folder editor are remembered and come before all of these
   (see Session.type_memory).
3. An App Store genre already in the local cache (from "Group by App Store category").
4. Words in the app's name or bundle id.

Nothing here touches the network. An app that matches nothing gets no type and stays loose.
"""

from __future__ import annotations

import re

TYPES = ["Social", "Messaging", "Entertainment", "Music", "Photo & Video", "Games", "Productivity",
         "Work", "Finance", "Shopping", "Food & Drink", "Travel", "Navigation", "Health & Fitness",
         "News", "Reading", "Education", "Weather", "Sports", "Lifestyle", "Utilities", "Developer"]

# Folder names by what you do, for people who think "I want to listen to something" rather than
# "where is Music". Several types can share a verb, and their apps then share a folder.
VERBS = {"Social": "Share", "Messaging": "Talk", "Entertainment": "Watch", "Music": "Listen",
         "Photo & Video": "Create", "Games": "Play", "Productivity": "Do", "Work": "Work", "Finance": "Pay",
         "Shopping": "Shop", "Food & Drink": "Eat", "Travel": "Travel", "Navigation": "Go",
         "Health & Fitness": "Move", "News": "Read", "Reading": "Read", "Education": "Learn",
         "Weather": "Check", "Sports": "Follow", "Lifestyle": "Live", "Utilities": "Use", "Developer": "Build"}


def by_verb(groups: dict[str, list[str]]) -> dict[str, list[str]]:
    """Type groups ({type: [ids]}) renamed by verb, with types that share a verb merged."""
    out: dict[str, list[str]] = {}
    for t, ids in groups.items():
        out.setdefault(VERBS.get(t, t), []).extend(ids)
    return out


# LSApplicationCategoryType, without the "public.app-category." prefix
DECLARED = {
    "social-networking": "Social", "entertainment": "Entertainment", "music": "Music",
    "photography": "Photo & Video", "video": "Photo & Video", "graphics-design": "Photo & Video",
    "productivity": "Productivity", "business": "Work", "finance": "Finance", "shopping": "Shopping",
    "food-and-drink": "Food & Drink", "travel": "Travel", "navigation": "Navigation",
    "healthcare-fitness": "Health & Fitness", "medical": "Health & Fitness", "news": "News",
    "magazines-and-newspapers": "News", "books": "Reading", "reference": "Reading",
    "education": "Education", "weather": "Weather", "sports": "Sports", "lifestyle": "Lifestyle",
    "utilities": "Utilities", "developer-tools": "Developer", "kids": "Education", "games": "Games",
}

# App Store primaryGenreName
GENRES = {
    "Social Networking": "Social", "Entertainment": "Entertainment", "Music": "Music",
    "Photo & Video": "Photo & Video", "Graphics & Design": "Photo & Video", "Games": "Games",
    "Productivity": "Productivity", "Business": "Work", "Finance": "Finance", "Shopping": "Shopping",
    "Food & Drink": "Food & Drink", "Travel": "Travel", "Navigation": "Navigation",
    "Health & Fitness": "Health & Fitness", "Medical": "Health & Fitness", "News": "News",
    "Magazines & Newspapers": "News", "Books": "Reading", "Book": "Reading", "Reference": "Reading",
    "Education": "Education", "Weather": "Weather", "Sports": "Sports", "Lifestyle": "Lifestyle",
    "Utilities": "Utilities", "Developer Tools": "Developer", "Kids": "Education",
}

# Well-known apps. Apple's built-in apps declare no category, so they are listed here.
KNOWN = {
    # Apple
    "com.apple.mobilesafari": "Utilities", "com.apple.Preferences": "Utilities", "com.apple.calculator": "Utilities",
    "com.apple.mobiletimer": "Utilities", "com.apple.compass": "Utilities", "com.apple.measure": "Utilities",
    "com.apple.Magnifier": "Utilities", "com.apple.VoiceMemos": "Utilities", "com.apple.DocumentsApp": "Utilities",
    "com.apple.findmy": "Utilities", "com.apple.shortcuts": "Utilities", "com.apple.AppStore": "Utilities",
    "com.apple.Passwords": "Utilities", "com.apple.Translate": "Utilities", "com.apple.tips": "Utilities",
    "com.apple.Home": "Utilities", "com.apple.Bridge": "Utilities", "com.apple.camera": "Photo & Video",
    "com.apple.mobileslideshow": "Photo & Video", "com.apple.iMovie": "Photo & Video", "com.apple.clips": "Photo & Video",
    "com.apple.Photo-Booth": "Photo & Video", "com.apple.MobileSMS": "Messaging", "com.apple.facetime": "Messaging",
    "com.apple.mobilephone": "Messaging", "com.apple.mobilemail": "Messaging", "com.apple.MobileAddressBook": "Messaging",
    "com.apple.Music": "Music", "com.apple.podcasts": "Music", "com.apple.mobilegarageband": "Music",
    "com.apple.musicrecognition": "Music", "com.apple.MobileStore": "Music", "com.apple.tv": "Entertainment",
    "com.apple.Fitness": "Health & Fitness", "com.apple.Health": "Health & Fitness", "com.apple.mobilenotes": "Productivity",
    "com.apple.reminders": "Productivity", "com.apple.mobilecal": "Productivity", "com.apple.freeform": "Productivity",
    "com.apple.Pages": "Productivity", "com.apple.Numbers": "Productivity", "com.apple.Keynote": "Productivity",
    "com.apple.journal": "Productivity", "com.apple.Maps": "Navigation", "com.apple.weather": "Weather",
    "com.apple.stocks": "Finance", "com.apple.Passbook": "Finance", "com.apple.news": "News",
    "com.apple.iBooks": "Reading", "com.apple.games": "Games", "com.apple.store.Jolly": "Shopping",
    "com.apple.dt.Xcode": "Developer", "com.apple.TestFlight": "Developer", "com.apple.Playgrounds": "Developer",
    # others
    "com.burbn.instagram": "Social", "com.facebook.Facebook": "Social", "com.atebits.Tweetie2": "Social",
    "com.zhiliaoapp.musically": "Social", "com.toyopagroup.picaboo": "Social", "com.reddit.Reddit": "Social",
    "com.linkedin.LinkedIn": "Social", "com.burbn.barcelona": "Social", "pinterest": "Social",
    "xyz.blueskyweb.app": "Social", "org.joinmastodon.app": "Social", "com.bereal.BRAssets": "Social",
    "net.whatsapp.WhatsApp": "Messaging", "com.facebook.Messenger": "Messaging", "ph.telegra.Telegraph": "Messaging",
    "org.whispersystems.signal": "Messaging", "com.hammerandchisel.discord": "Messaging", "com.tencent.xin": "Messaging",
    "jp.naver.line": "Messaging", "com.google.Gmail": "Messaging", "com.microsoft.Office.Outlook": "Messaging",
    "com.tinyspeck.chatlyio": "Work", "com.microsoft.skype.teams": "Work", "us.zoom.videomeetings": "Work",
    "com.google.Meet": "Work", "com.atlassian.jira.app": "Work", "com.getdropbox.Dropbox": "Work",
    "com.google.Drive": "Work", "com.microsoft.skydrive": "Work", "notion.id": "Productivity",
    "com.microsoft.Office.Word": "Productivity", "com.microsoft.Office.Excel": "Productivity",
    "com.microsoft.Office.Powerpoint": "Productivity", "com.google.Docs": "Productivity", "com.google.Sheets": "Productivity",
    "com.google.calendar": "Productivity", "com.todoist.ios": "Productivity", "com.evernote.iPhone.Evernote": "Productivity",
    "com.google.ios.youtube": "Entertainment", "com.netflix.Netflix": "Entertainment", "com.disney.disneyplus": "Entertainment",
    "com.amazon.aiv.AIVApp": "Entertainment", "tv.twitch": "Entertainment", "uk.co.bbc.iplayer": "Entertainment",
    "com.hbo.hbonow": "Entertainment", "com.spotify.client": "Music", "com.google.ios.youtubemusic": "Music",
    "com.soundcloud.TouchApp": "Music", "com.shazam.Shazam": "Music", "com.audible.iphone": "Reading",
    "com.amazon.Lassen": "Reading", "com.google.photos": "Photo & Video", "com.adobe.lrmobile": "Photo & Video",
    "com.visualsupply.cam": "Photo & Video", "com.canva.canvaeditor": "Photo & Video", "com.amazon.Amazon": "Shopping",
    "com.ebay.iphone": "Shopping", "com.etsy.etsyforios": "Shopping", "com.paypal.PPClient": "Finance",
    "com.squareup.cash": "Finance", "com.revolut.revolut": "Finance", "co.uk.getmondo": "Finance",
    "net.kortina.labs.Venmo": "Finance", "com.vilcsak.bitcoin2": "Finance", "com.ubercab.UberClient": "Travel",
    "com.airbnb.app": "Travel", "com.booking.BookingApp": "Travel", "com.thetrainline": "Travel",
    "com.google.Maps": "Navigation", "com.waze.iphone": "Navigation", "com.citymapper.Citymapper": "Navigation",
    "com.ubercab.UberEats": "Food & Drink", "com.deliveroo.orderapp": "Food & Drink", "doordash.DoorDashConsumer": "Food & Drink",
    "com.starbucks.mystarbucks": "Food & Drink", "com.strava.stravaride": "Health & Fitness",
    "com.myfitnesspal.mfp": "Health & Fitness", "com.calm.calmapp": "Health & Fitness", "com.duolingo.DuolingoMobile": "Education",
    "com.google.chrome.ios": "Utilities", "org.mozilla.ios.Firefox": "Utilities", "com.openai.chat": "Productivity",
    "com.anthropic.claude": "Productivity", "com.github.stormbreaker.prod": "Developer",
    "com.1password.1password": "Utilities", "com.google.Authenticator": "Utilities",
}

# More well-known apps, by type. Add yours here: one bundle id per word.
_MORE = {
    "Social": (
        "com.tumblr.tumblr com.cardify.tinder co.hinge.mobile.ios"),
    "Messaging": (
        "com.viber com.skype.skype com.readdle.smartemail ch.protonmail.protonmail"),
    "Work": (
        "com.trello.trello net.box.BoxNet com.salesforce.chatter com.microsoft.officemobile "
        "com.adobe.Adobe-Reader"),
    "Productivity": (
        "com.microsoft.onenote com.google.Slides com.google.Keep com.culturedcode.ThingsiPhone md.obsidian "
        "com.agiletortoise.Drafts5 com.flexibits.fantastical2.iphone com.google.gemini com.microsoft.copilot "
        "ai.perplexity.app"),
    "Entertainment": (
        "com.wbd.stream com.hulu.plus com.peacocktv.peacock com.plexapp.plex com.imdb.imdb "
        "com.crunchyroll.iphone com.channel4.4od"),
    "Music": (
        "com.amazon.mp3.AmazonCloudPlayer com.pandora com.aspiro.TIDAL com.deezer.Deezer fm.overcast.overcast "
        "au.com.shiftyjelly.podcasts com.bandcamp.client com.sonos.SonosController"),
    "Reading": (
        "com.medium.reader com.ideashower.ReadItLaterPro com.marcoarment.instapaperpro org.wikimedia.wikipedia"),
    "Photo & Video": (
        "com.lemon.lvoverseas com.niksoftware.snapseedforipad com.adobe.PSMobile"),
    "Shopping": (
        "com.alibaba.iAliexpress com.contextlogic.Wish com.zzkko com.einnovation.temu com.walmart.electronics "
        "com.target.Target com.shopify.arrive"),
    "Finance": (
        "com.yourcompany.PPClient com.transferwise.Transferwise com.binance.dev com.robinhood.release.Robinhood "
        "com.chase"),
    "Travel": (
        "com.zimride.instant com.tripadvisor.LocalPicks com.expedia.booking net.skyscanner.iphone "
        "com.kayak.travel ee.taxify.taxify com.limebike com.grabtaxi.iphone"),
    "Food & Drink": (
        "com.grubhub.search com.mcdonalds.gma com.yelp.yelpiphone com.opentable.OpenTable"),
    "Health & Fitness": (
        "com.getsomeheadspace.headspace com.fitbit.FitbitMobile com.nike.nikeplus-gps com.garmin.connect.mobile "
        "com.ouraring.oura com.whoop.iphone"),
    "Education": (
        "org.khanacademy.Khan-Academy com.google.Classroom com.instructure.icanvas"),
    "News": (
        "com.nytimes.NYTimes uk.co.bbc.news uk.co.guardian.iphone2 com.cnn.iphone com.flipboard.flipboard-ipad"),
    "Weather": (
        "com.weather.TWC com.grailr.CARROTweather"),
    "Sports": (
        "com.espn.ScoreCenter"),
    "Games": (
        "com.supercell.magic com.supercell.laser com.king.candycrushsaga com.mojang.minecraftpe "
        "com.roblox.robloxmobile com.nianticlabs.pokemongo com.innersloth.amongus com.chess.iphone "
        "com.nytimes.crossword com.valvesoftware.Steam"),
    "Utilities": (
        "com.brave.ios.browser com.duckduckgo.mobile.ios com.microsoft.msedge com.agilebits.onepassword-ios "
        "com.microsoft.azureauthenticator com.authy com.lastpass.ilastpass com.8bit.bitwarden "
        "com.google.Translate com.google.GoogleMobile com.wireguard.ios io.tailscale.ipn.ios com.amazon.echo "
        "com.google.Chromecast com.philips.lighting.hue2 dk.simonbs.Scriptable"),
    "Developer": (
        "com.crystalnix.ServerAuditor com.apple.developer"),
}
for _type, _ids in _MORE.items():
    for _id in _ids.split():
        KNOWN.setdefault(_id, _type)

# Words in a name or bundle id, checked in this order (first match wins).
WORDS = [
    ("Games", r"game|games|puzzle|chess|sudoku|solitaire|minecraft|roblox|arcade|playstation|xbox|nintendo|steam"),
    ("Finance", r"bank|banking|wallet|pay|invest|trading|crypto|finance|budget|tax|insurance|pension|mortgage|stocks"),
    ("Messaging", r"messenger|messages|chat|mail|sms|whatsapp|telegram|signal"),
    ("Social", r"social|dating|community|forum"),
    ("Music", r"music|radio|podcast|audio|fm|spotify|player|tuner|piano|guitar"),
    ("Photo & Video", r"photo|photos|camera|video|editor|gallery|scanner|filter|collage"),
    ("Entertainment", r"tv|stream|streaming|movie|movies|cinema|film|player|netflix|ticket|tickets"),
    ("Food & Drink", r"food|eats|pizza|burger|coffee|restaurant|recipe|recipes|delivery|grocery|groceries|takeaway"),
    ("Shopping", r"shop|shopping|store|market|deals|outlet|fashion"),
    ("Navigation", r"maps|map|navigation|gps|transit|parking"),
    ("Travel", r"travel|flight|flights|airline|airways|hotel|hotels|rail|train|trains|taxi|booking|trip|bus"),
    ("Health & Fitness", r"health|fitness|workout|gym|run|running|yoga|sleep|meditation|diet|pharmacy|doctor|clinic|nhs"),
    ("Weather", r"weather|forecast|radar"),
    ("Sports", r"sport|sports|football|soccer|golf|league|cricket|tennis|nba|nfl|f1"),
    ("News", r"news|times|post|guardian|bbc|cnn|journal|daily"),
    ("Reading", r"book|books|reader|kindle|library|comics|dictionary|wiki|wikipedia"),
    ("Education", r"learn|learning|school|university|course|courses|study|class|classroom|language|kids"),
    ("Work", r"office|work|meeting|meetings|teams|slack|zoom|workspace|crm|vpn|remote"),
    ("Productivity", r"notes|note|todo|tasks|task|calendar|planner|docs|sheets|pdf|scan|reminder"),
    ("Developer", r"developer|terminal|ssh|git|code|testflight"),
    ("Utilities", r"calculator|clock|files|browser|settings|authenticator|password|passwords|keyboard|wifi|remote|flashlight|qr"),
]
_WORDS = [(t, re.compile(rf"(?<![a-z])(?:{pat})(?![a-z])")) for t, pat in WORDS]


def _split(text: str) -> str:
    """'MyBankApp' and 'com.acme.my_bank' both give words a pattern can match."""
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    return re.sub(r"[^a-z0-9&]+", " ", text.lower())


def classify(bundle_id: str, name: str = "", declared: str | None = None, genre: str | None = None) -> str | None:
    """The app's type, or None when nothing says what it is."""
    if declared:
        key = str(declared).removeprefix("public.app-category.")
        if key in DECLARED:
            return DECLARED[key]
        if key.endswith("-games"):
            return "Games"
    if bundle_id in KNOWN:
        return KNOWN[bundle_id]
    if genre:
        if genre in GENRES:
            return GENRES[genre]
        if genre == "Apple":
            pass  # the placeholder fetch_categories stores for Apple's apps says nothing
    words = _split(name) + " | " + _split(bundle_id.split(".", 2)[-1] if bundle_id.count(".") >= 2 else bundle_id)
    for t, pat in _WORDS:
        if pat.search(words):
            return t
    return None
