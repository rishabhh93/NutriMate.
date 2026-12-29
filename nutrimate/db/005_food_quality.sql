-- How much to trust a food's per-100 g numbers.
--   NULL         measured table data (USDA) or the user's own estimates
--   chatgpt      INDB dish whose numbers were replaced by a checked ChatGPT estimate
--   unverified   INDB dish not yet checked (INDB recipes often count frying oil or cooking water wrongly)
--   implausible  INDB dish whose numbers cannot be right (> 900 kcal/100 g, or kcal far from 4P+4C+9F)
-- Keep the rule in step with calc.implausible_reason.
ALTER TABLE food ADD COLUMN quality TEXT CHECK (quality IN ('chatgpt', 'unverified', 'implausible'));
UPDATE food SET quality = CASE
    WHEN kcal_100g > 900
      OR (kcal_100g >= 20 AND abs(4 * protein_100g + 4 * carb_100g + 9 * fat_100g - kcal_100g) > 0.25 * kcal_100g)
    THEN 'implausible' ELSE 'unverified' END
WHERE source = 'indb';
