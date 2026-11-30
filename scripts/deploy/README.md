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
3. בסוף ההתקנה הדפדפן נפתח בכתובת **http://localhost:8790**.

אם הפורט תפוס, בחרו פורט אחר: `install.ps1 -WebPort 8800`.

## שימוש יומיומי
- המערכת עולה מחדש אוטומטית יחד עם Docker Desktop.
- **עצירה:** `docker compose --project-directory app stop`
- **הפעלה:** `docker compose --project-directory app up -d`
- הקבצים שיוצרים נשמרים בתיקייה `app\data\exports`.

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

---

## English summary
- **Requirements:** Docker Desktop, 8 GB RAM, internet unless the package includes `images/`.
- **Install:** unzip the package, then run `powershell -ExecutionPolicy Bypass -File install.ps1` (Windows) or `./install.sh`. Open http://localhost:8790.
- **Options:** `-WebPort`, `-DbPort`, `-ProjectName` and `-ReplaceData`, which overwrites the existing database.
- **Uninstall:** `docker compose --project-directory app down -v`.
- **Secrets:** none are included. Put a Gemini key in `app/.secrets/` only if you need extraction.
