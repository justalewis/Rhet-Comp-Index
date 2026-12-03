// static/js/shared/authors.js
//
// Surname of a stored author name, skipping a generational suffix.
//
// articles.authors holds "Given Family; Given Family", and the viz labels take
// the last word of a name as the surname. A name ending in a suffix ("Victor
// Villanueva Jr.") would then label as "Jr.". surname() skips the suffix.
//
// Mirrors surnames.py on the server; change both together.

const JR_SR = new Set(["jr", "sr"]);
// Roman numerals only in capitals, so a surname such as "Ii" is kept.
const ROMAN = new Set(["II", "III", "IV"]);

// True for "Jr.", "Jr", "Sr.", "Sr", "II", "III", "IV" (a trailing comma or
// period is ignored).
export function isNameSuffix(word) {
  const w = String(word || "").replace(/[.,]+$/, "");
  return JR_SR.has(w.toLowerCase()) || ROMAN.has(w);
}

// "Victor Villanueva Jr." -> "Villanueva"; "E.D. Hirsch, Jr." -> "Hirsch";
// "Jane Smith" -> "Smith"; "" -> "".
export function surname(name) {
  const words = String(name || "").split(/\s+/).filter(Boolean);
  if (!words.length) return "";
  let stripped = false;
  while (words.length > 1 &&
         (isNameSuffix(words[words.length - 1]) ||
          (stripped && !words[words.length - 1].replace(/^,+|,+$/g, "")))) {
    words.pop();
    stripped = true;
  }
  const last = words[words.length - 1];
  // "Hirsch, Jr.": the comma belonged to the suffix.
  return stripped ? last.replace(/,+$/, "") : last;
}

// Surname of the first name in a "A B; C D" authors string.
export function firstAuthorSurname(authors) {
  return surname(String(authors || "").split(";")[0]);
}
