---
name: israeli-math-curriculum
description: Canonical Israeli math curriculum taxonomy (grades ז–יב, הקבצות, 3/4/5 יח"ל, Bagrut questionnaire codes, domains/topics) and the normalization rules for tagging or filtering exercises. Use whenever classifying an exercise, normalizing metadata, or turning a Hebrew request like "כיתה י' 4 יח"ל גאומטריה" into search filters.
---

# Israeli Math Curriculum Taxonomy

Always store and filter by the **code** column. Show the **Hebrew label** to users.
The database enforces these codes, so a value outside the lists is rejected. Put unknowns in `metadata_notes` and set `needs_review = true`.

## Grade (`grade`), an integer
| code | Hebrew | accepted input variants |
|---|---|---|
| 7 | ז' | ז, ז', ז׳, כיתה ז, seventh |
| 8 | ח' | ח, ח', ח׳ |
| 9 | ט' | ט, ט', ט׳ |
| 10 | י' | י, י', י׳ |
| 11 | י"א | יא, י"א, י״א |
| 12 | י"ב | יב, י"ב, י״ב |

Normalization: strip spaces, geresh (' ׳) and gershayim (" ״), then map.

## Level (`level`)
| code | Hebrew | grades |
|---|---|---|
| MS_A | הקבצה א' | 7–9 |
| MS_B | הקבצה ב' | 7–9 |
| MS_C | הקבצה ג' | 7–9 |
| MS_ATUDA | עתודה מדעית | 7–9 |
| U3 | 3 יח"ל | 10–12 |
| U4 | 4 יח"ל | 10–12 |
| U5 | 5 יח"ל | 10–12 |

Variants: "3 יחל", "3 יח״ל", "שלוש יחידות", "3U" all map to `U3`.

## Bagrut questionnaire (`bagrut_code`), a string
Normalize to 5 digits with a `35` prefix: "שאלון 371" → `35371`, "035371" → `35371`, "371" → `35371`.
Old 3-digit codes (801–807) stay as they are.

| level | current or recent codes | older codes |
|---|---|---|
| U3 | 35371, 35372, 35182, 35381, 35382 | 801, 802, 803 |
| U4 | 35471, 35472, 35481, 35482 | 804, 805 |
| U5 | 35571, 35572, 35581, 35582 | 806, 807 |

> These are seed values: **check them against the Ministry of Education list before release.** If a code isn't listed but matches the 35xxx pattern, accept it and set `needs_review = true`.
> A questionnaire code tells you the level. For example, 3537x/3538x/35182 means U3, so fill in the level if it's missing.
> Some codes also fix the grade (`ref_bagrut.typical_grade`, user decision 2026-11-30): **35371 → grade 11, 35372 → grade 12**. This overrides a guessed grade. For other codes keep the grade as found.

## Domain (`domain`) and topics
| code | Hebrew (accepted synonyms) | example topics (`topics[]`) |
|---|---|---|
| ALG | אלגברה | משוואות, אי-שוויונות, משוואה ריבועית, מערכת משוואות, חזקות ושורשים |
| WORD | בעיות מילוליות | תנועה, הספק, קנייה ומכירה, אחוזים |
| FUNC | פונקציות | פונקציה קווית, פרבולה, נקודות חיתוך, תחומי עלייה וירידה |
| GEO | גאומטריה / גיאומטריה (במישור) | משולשים, דמיון, חפיפה, מעגל, מרובעים, פיתגורס |
| ANAGEO | גאומטריה אנליטית | ישר, מרחק, מעגל במערכת צירים |
| SPACE | גאומטריה במרחב / ראייה מרחבית | תיבה, מנסרה, פירמידה, גליל, חרוט, פריסה |
| TRIG | טריגונומטריה | משולש ישר-זווית, משפט הסינוסים, משפט הקוסינוסים |
| CALC | חדו"א / חשבון דיפרנציאלי ואינטגרלי | נגזרת, חקירת פונקציה, משיק, בעיות קיצון, אינטגרל, שטח |
| SEQ | סדרות | חשבונית, הנדסית, נוסחת נסיגה |
| GROWTH | גדילה ודעיכה | ריבית, דעיכה מעריכית |
| LP | תכנון לינארי | אילוצים, תחום אפשרי, פונקציית מטרה |
| PROB | הסתברות | עץ, הסתברות מותנית, בינומית |
| STAT | סטטיסטיקה | ממוצע, חציון, סטיית תקן, התפלגות נורמלית |
| VEC | וקטורים | וקטורים במרחב, מכפלה סקלרית |
| CPLX | מספרים מרוכבים | הצגה קוטבית, דה-מואבר |

If an exercise covers two areas (for example probability inside a word problem), put the main one in `domain` and list both under `topics`.

## Difficulty (`difficulty`)
1 = קל (one step, direct use of a formula) · 2 = בינוני (several steps) · 3 = קשה (a proof, combines topics, or has 4 or more sub-questions that build on each other).

## Source type (`source_type`)
EXAM מבחן · MOCK מתכונת · BAGRUT בגרות · WORKSHEET דף עבודה · COLLECTION אוסף שאלות · TEACHING משאבי הוראה

### Codes from the NAS library
- `183` → `35183`, level **U4** (confirmed by the user on 2026-11-29). Example: "עבודה להגשה שאלון 183 (תלמידי 4 יחל)".
- `172` → `35172`, level **U3** (confirmed by the user on 2026-11-30). No fixed grade.
- `173` is **not mapped yet** (it's a top-level NAS folder). Store the raw value `173`, set `needs_review = true`, and don't guess the level.

## Language
Index **Hebrew only**. Skip Russian translations (file name contains "רוסית", or the text is mostly Cyrillic): record them in the file registry with `status = 'skipped_language'`, and don't extract exercises from them.

## Clues in folder and file names (use them as hints, not facts)
- NAS `Docs by Sheelon`: the top-level folder name is the questionnaire code (`371` → 35371, `372` → 35372, `801`/`802`/`803` → old U3 codes).
- `mivhanim_YYYY_YYYY` / `mivhanim_YYYY-YYYY` gives the school year. `בחינות הבגרות` means BAGRUT. `Nushaot` is formula sheets, not exercises. Skip it.
- "רוסית" in a file name means a Russian translation. Skip it (see Language).
- "מתכונת" means MOCK. "בגרות" plus a year or season (קיץ/חורף תשפ"ד) means BAGRUT.
- "שאלון 371" gives the bagrut_code. "יב 3 יחל" gives grade 12 and U3.
- Hebrew years: תשפ"ד = 2023/24, תשפ"ה = 2024/25.
