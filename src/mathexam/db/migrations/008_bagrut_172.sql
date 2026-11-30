-- 008: questionnaire 172 = 35172, 3 יח"ל (confirmed by the user 2026-11-30); no typical grade
INSERT INTO ref_bagrut (code, level, verified) VALUES ('35172', 'U3', true)
    ON CONFLICT (code) DO UPDATE SET level = EXCLUDED.level, verified = true;
