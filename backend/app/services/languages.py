"""Supported report languages and deterministic offline fallback copy."""

from typing import Any

DEFAULT_LANGUAGE = "en"

SUPPORTED_LANGUAGES: dict[str, dict[str, str]] = {
    "en": {"label": "English", "native_name": "English"},
    "hi": {"label": "Hindi", "native_name": "हिन्दी"},
    "kn": {"label": "Kannada", "native_name": "ಕನ್ನಡ"},
    "ta": {"label": "Tamil", "native_name": "தமிழ்"},
    "te": {"label": "Telugu", "native_name": "తెలుగు"},
    "mr": {"label": "Marathi", "native_name": "मराठी"},
    "bn": {"label": "Bengali", "native_name": "বাংলা"},
    "gu": {"label": "Gujarati", "native_name": "ગુજરાતી"},
    "ml": {"label": "Malayalam", "native_name": "മലയാളം"},
    "pa": {"label": "Punjabi", "native_name": "ਪੰਜਾਬੀ"},
    "es": {"label": "Spanish", "native_name": "Español"},
    "fr": {"label": "French", "native_name": "Français"},
    "de": {"label": "German", "native_name": "Deutsch"},
    "ja": {"label": "Japanese", "native_name": "日本語"},
    "ar": {"label": "Arabic", "native_name": "العربية"},
    "zh": {"label": "Mandarin", "native_name": "中文（普通话）"},
    "pt": {"label": "Portuguese", "native_name": "Português"},
}

# Deterministic offline fallback for the standard executive-summary disclaimer.
# Arbitrary claim text cannot be translated without an LLM, so the offline
# fallback preserves source claims/rationales verbatim while localizing this
# scaffold copy and keeping every status, citation and provenance hash intact.
OFFLINE_SUMMARIES: dict[str, str] = {
    "en": (
        "This report is an evidence-review draft. It distinguishes retrieved material from "
        "verified conclusions. Do not rely on it as legal, financial, procurement or compliance "
        "advice without qualified review."
    ),
    "hi": (
        "यह रिपोर्ट एक साक्ष्य-समीक्षा मसौदा है। यह प्राप्त सामग्री और सत्यापित निष्कर्षों के बीच अंतर "
        "करती है। योग्य समीक्षा के बिना इसे कानूनी, वित्तीय, खरीद या अनुपालन सलाह के रूप में उपयोग न करें।"
    ),
    "kn": (
        "ಈ ವರದಿಯು ಸಾಕ್ಷ್ಯ-ಪರಿಶೀಲನಾ ಕರಡು ಆಗಿದೆ. ಇದು ಸಂಗ್ರಹಿಸಿದ ಮಾಹಿತಿ ಮತ್ತು ಪರಿಶೀಲಿಸಿದ ತೀರ್ಮಾನಗಳ "
        "ನಡುವೆ ವ್ಯತ್ಯಾಸವನ್ನು ಸ್ಪಷ್ಟಪಡಿಸುತ್ತದೆ. ಅರ್ಹ ಪರಿಶೀಲನೆಯಿಲ್ಲದೆ ಇದನ್ನು ಕಾನೂನು, ಹಣಕಾಸು, ಖರೀದಿ "
        "ಅಥವಾ ಅನುಸರಣಾ ಸಲಹೆಯಾಗಿ ಬಳಸಬೇಡಿ."
    ),
    "ta": (
        "இந்த அறிக்கை சான்று-மதிப்பாய்வு வரைவு ஆகும். இது சேகரிக்கப்பட்ட தகவலுக்கும் சரிபார்க்கப்பட்ட "
        "முடிவுகளுக்கும் இடையேயான வேறுபாட்டைக் காட்டுகிறது. தகுதியான மதிப்பாய்வு இல்லாமல் இதை சட்ட, "
        "நிதி, கொள்முதல் அல்லது இணக்க ஆலோசனையாக நம்ப வேண்டாம்."
    ),
    "te": (
        "ఈ నివేదిక ఆధార-సమీక్షా ముసాయిదా. ఇది సేకరించిన సమాచారం మరియు ధృవీకరించిన ముగింపుల మధ్య "
        "భేదాన్ని స్పష్టం చేస్తుంది. అర్హత కలిగిన సమీక్ష లేకుండా దీన్ని చట్టపరమైన, ఆర్థిక, కొనుగోలు లేదా "
        "అనుసరణ సలహాగా ఉపయోగించవద్దు."
    ),
    "mr": (
        "हा अहवाल पुरावा-पुनरावलोकनाचा मसुदा आहे. तो मिळवलेली माहिती आणि सत्यापित निष्कर्ष यांच्यातील "
        "फरक स्पष्ट करतो. पात्र पुनरावलोकनाशिवाय त्याचा कायदेशीर, आर्थिक, खरेदी किंवा अनुपालन सल्ला "
        "म्हणून वापर करू नका."
    ),
    "bn": (
        "এই প্রতিবেদনটি একটি প্রমাণ-পর্যালোচনা খসড়া। এটি সংগ্রহ করা তথ্য এবং যাচাইকৃত সিদ্ধান্তের মধ্যে "
        "পার্থক্য স্পষ্ট করে। যোগ্য পর্যালোচনা ছাড়া এটিকে আইনি, আর্থিক, ক্রয় বা সম্মতি পরামর্শ হিসেবে "
        "ব্যবহার করবেন না।"
    ),
    "gu": (
        "આ અહેવાલ પુરાવા-સમીક્ષા મુસદ્દો છે. તે એકત્રિત માહિતી અને ચકાસાયેલા તારણો વચ્ચેનો ભેદ સ્પષ્ટ "
        "કરે છે. લાયક સમીક્ષા વિના તેનો કાયદેસર, નાણાકીય, ખરીદી કે અનુપાલન સલાહ તરીકે ઉપયોગ કરશો નહીં."
    ),
    "ml": (
        "ഈ റിപ്പോർട്ട് ഒരു തെളിവ്-അവലോകന കരടാണ്. ശേഖരിച്ച വിവരങ്ങളും പരിശോധിച്ച നിഗമനങ്ങളും "
        "തമ്മിലുള്ള വ്യത്യാസം ഇത് വ്യക്തമാക്കുന്നു. യോഗ്യമായ അവലോകനമില്ലാതെ ഇത് നിയമപരമായ, സാമ്പത്തിക, "
        "സംഭരണ അല്ലെങ്കിൽ അനുസരണ ഉപദേശമായി ഉപയോഗിക്കരുത്."
    ),
    "pa": (
        "ਇਹ ਰਿਪੋਰਟ ਸਬੂਤ-ਸਮੀਖਿਆ ਦਾ ਖਰੜਾ ਹੈ। ਇਹ ਇਕੱਠੀ ਕੀਤੀ ਜਾਣਕਾਰੀ ਅਤੇ ਤਸਦੀਕ ਕੀਤੇ ਨਤੀਜਿਆਂ ਵਿਚਕਾਰ "
        "ਫ਼ਰਕ ਸਪੱਸ਼ਟ ਕਰਦੀ ਹੈ। ਯੋਗ ਸਮੀਖਿਆ ਤੋਂ ਬਿਨਾਂ ਇਸਨੂੰ ਕਾਨੂੰਨੀ, ਵਿੱਤੀ, ਖਰੀਦ ਜਾਂ ਪਾਲਣਾ ਸਲਾਹ ਵਜੋਂ "
        "ਨਾ ਵਰਤੋ।"
    ),
    "es": (
        "Este informe es un borrador de revisión de evidencia. Distingue el material recuperado de "
        "las conclusiones verificadas. No lo utilice como asesoramiento legal, financiero, de "
        "contratación o de cumplimiento sin una revisión cualificada."
    ),
    "fr": (
        "Ce rapport est un projet de revue des preuves. Il distingue les éléments collectés des "
        "conclusions vérifiées. Ne l'utilisez pas comme conseil juridique, financier, d'achat ou "
        "de conformité sans un examen qualifié."
    ),
    "de": (
        "Dieser Bericht ist ein Entwurf zur Evidenzprüfung. Er unterscheidet zwischen abgerufenen "
        "Materialien und verifizierten Schlussfolgerungen. Nutzen Sie ihn nicht als Rechts-, "
        "Finanz-, Beschaffungs- oder Compliance-Beratung ohne qualifizierte Prüfung."
    ),
    "ja": (
        "本レポートは証拠レビューの草案です。取得した資料と検証済みの結論を区別して示しています。"
        "資格のある専門家による確認なしに、法的・財務・調達・コンプライアンス上の助言として利用しないでください。"
    ),
    "ar": (
        "هذا التقرير مسودة لمراجعة الأدلة. وهو يميز بين المواد المسترجعة والاستنتاجات التي تم التحقق منها. "
        "لا تعتمد عليه كمشورة قانونية أو مالية أو شرائية أو تنظيمية دون مراجعة مؤهلة."
    ),
    "zh": (
        "本报告是一份证据审查草稿，用于区分已检索材料与经验证的结论。未经合格专业审查，请勿将其作为"
        "法律、财务、采购或合规建议使用。"
    ),
    "pt": (
        "Este relatório é um rascunho de revisão de evidências. Ele distingue o material recuperado "
        "das conclusões verificadas. Não o utilize como orientação jurídica, financeira, de compras "
        "ou de conformidade sem revisão qualificada."
    ),
}


def normalize_language_code(value: str | None) -> str | None:
    """Resolve an ISO code, English label, or native language name to a supported code."""
    if value is None:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    lowered = raw.casefold()
    for code, info in SUPPORTED_LANGUAGES.items():
        if lowered == code.casefold():
            return code
        if lowered in {info["label"].casefold(), info["native_name"].casefold()}:
            return code
    return None


def language_label(code: str) -> str:
    return SUPPORTED_LANGUAGES.get(code, SUPPORTED_LANGUAGES[DEFAULT_LANGUAGE])["label"]


def list_languages() -> list[dict[str, Any]]:
    return [
        {
            "code": code,
            "label": info["label"],
            "native_name": info["native_name"],
        }
        for code, info in SUPPORTED_LANGUAGES.items()
    ]


def offline_summary(code: str) -> str:
    return OFFLINE_SUMMARIES.get(code, OFFLINE_SUMMARIES[DEFAULT_LANGUAGE])
