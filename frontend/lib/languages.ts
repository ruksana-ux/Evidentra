export type LanguageOption = {
  code: string;
  label: string;
  native_name: string;
};

// Supported domestic Indian and global report languages. Order matches
// backend/app/services/languages.py.
export const LANGUAGES: LanguageOption[] = [
  { code: "en", label: "English", native_name: "English" },
  { code: "hi", label: "Hindi", native_name: "हिन्दी" },
  { code: "kn", label: "Kannada", native_name: "ಕನ್ನಡ" },
  { code: "ta", label: "Tamil", native_name: "தமிழ்" },
  { code: "te", label: "Telugu", native_name: "తెలుగు" },
  { code: "mr", label: "Marathi", native_name: "मराठी" },
  { code: "bn", label: "Bengali", native_name: "বাংলা" },
  { code: "gu", label: "Gujarati", native_name: "ગુજરાતી" },
  { code: "ml", label: "Malayalam", native_name: "മലയാളം" },
  { code: "pa", label: "Punjabi", native_name: "ਪੰਜਾਬੀ" },
  { code: "es", label: "Spanish", native_name: "Español" },
  { code: "fr", label: "French", native_name: "Français" },
  { code: "de", label: "German", native_name: "Deutsch" },
  { code: "ja", label: "Japanese", native_name: "日本語" },
  { code: "ar", label: "Arabic", native_name: "العربية" },
  { code: "zh", label: "Mandarin", native_name: "中文（普通话）" },
  { code: "pt", label: "Portuguese", native_name: "Português" },
];

export function languageLabel(code: string | null | undefined): string {
  const match = LANGUAGES.find((language) => language.code === code);
  return match ? match.label : "English";
}

export function languageOptionLabel(language: LanguageOption): string {
  return language.native_name && language.native_name !== language.label
    ? `${language.label} · ${language.native_name}`
    : language.label;
}
