<div dir="rtl">

# MathExamBuilder: התקנה במחשב חדש

מאגר תרגילי מתמטיקה בעברית ובונה מבחנים: חיפוש בדפדפן, בחירת תרגילים ויצירת קובץ Word בעברית עם נוסחאות.

## דרישות
- **Docker Desktop** מותקן ופועל (Windows 10/11, macOS או Linux): https://www.docker.com/products/docker-desktop/
- 8 GB זיכרון ו־10 GB מקום פנוי בדיסק.
- **אינטרנט** בהתקנה הראשונה, אלא אם זו חבילה **מלאה (offline)**: לחבילה כזו יש תיקייה בשם `images`.

## התקנה
1. פתחו את קובץ ה־zip לתיקייה קבועה, למשל `C:\MathExamBuilder`. אחרי ההתקנה אל תעבירו את התיקייה למקום אחר.
2. **Windows:** פתחו PowerShell בתיקייה והריצו:
   ```
   powershell -ExecutionPolicy Bypass -File install.ps1
   ```
   **Mac/Linux:** `./install.sh`
3. בסוף ההתקנה הדפדפן נפתח בכתובת **http://localhost:8790**, ועל שולחן העבודה נוצר קיצור דרך בשם **MathExamBuilder**.

אם הפורט תפוס, בחרו פורט אחר: `install.ps1 -WebPort 8800`.

> **איך יוצרים מבחן?** ההסבר המלא, צעד אחר צעד, נמצא בקובץ [מדריך למורה.md](מדריך%20למורה.md).

## שימוש יומיומי
- **הפעלה:** לחיצה כפולה על קיצור הדרך **MathExamBuilder** בשולחן העבודה, או על `Start MathExamBuilder.cmd` בתיקייה. הסקריפט:
  - מפעיל את Docker Desktop אם הוא סגור;
  - מעלה את המערכת;
  - פותח את הדפדפן.
- **עצירה:** `Stop MathExamBuilder.cmd`. המאגר נשמר.
- **בדיקת מצב:** `powershell -ExecutionPolicy Bypass -File start.ps1 -Status`
- הקבצים שיוצרים נשמרים בתיקייה `app\data\exports`.

## אם הדפדפן מציג "localhost refused to connect"
הריצו את `Start MathExamBuilder.cmd`. אם יש תקלה, החלון יישאר פתוח ויציג:
- את מצב הרכיבים;
- את יומן השגיאות;
- הצעה לתיקון.

הסיבות הנפוצות:
- Docker Desktop סגור.
- הפורט תפוס. אפשר לשנות את `WEB_HOST_PORT` בקובץ `app\.env`.
- הכונן לא משותף עם Docker. מתקנים ב־Docker Desktop: Settings ← Resources ← File sharing.
- הדפדפן פתוח במחשב אחר. המערכת זמינה רק במחשב שבו היא מותקנת.

## עדכון לגרסה חדשה
פתחו את החבילה החדשה לתיקייה חדשה והריצו בה `install.ps1`.
- המאגר הקיים נשמר כמו שהוא.
- כדי לטעון במקומו את המאגר שבחבילה, הוסיפו `-ReplaceData`. **זה מוחק את המאגר הנוכחי**, כולל כל אישור או תיקון שנעשה בו.

## הסרה
```
docker compose --project-directory app down -v
```
הפקודה מוחקת גם את מסד הנתונים.

## שימוש עם Claude Code (לא חובה)
פתחו את התיקייה `app` ב־Claude Code. הסוכנים, הכלים וההנחיות כלולים בה.

כדי לחלץ מבחנים חדשים צריך מפתח Gemini: שמרו אותו בקובץ `app\.secrets\gemini_api_key.txt`. אין מפתחות בחבילה, וכל מחשב צריך מפתח משלו.

</div>

---

## English summary
- **Requirements:** Docker Desktop, 8 GB RAM, internet unless the package includes `images/`.
- **Install:** unzip the package, then run `powershell -ExecutionPolicy Bypass -File install.ps1` (Windows) or `./install.sh`. Open http://localhost:8790.
- **Daily use:** `Start MathExamBuilder.cmd` (or the desktop shortcut) and `Stop MathExamBuilder.cmd`; on Mac/Linux `./start.sh [stop|status]`. On failure, start prints the container status, the web log and a hint.
- **Options:** `-WebPort`, `-DbPort`, `-ProjectName` and `-ReplaceData`, which overwrites the existing database.
- **Uninstall:** `docker compose --project-directory app down -v`.
- **Secrets:** none are included. Put a Gemini key in `app/.secrets/` only if you need extraction.
