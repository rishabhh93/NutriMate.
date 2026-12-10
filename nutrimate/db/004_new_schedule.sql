-- New reminder schedule (local IST): no breakfast ask, lunch 15:00, snack 18:00,
-- dinner 22:00, daily summary at midnight (00:00 still counts as the same day: the day starts 04:00).
UPDATE reminder_slot SET enabled = 0 WHERE name = 'breakfast';
UPDATE reminder_slot SET local_time = '15:00', enabled = 1 WHERE name = 'lunch';
UPDATE reminder_slot SET local_time = '18:00', enabled = 1 WHERE name = 'snack';
UPDATE reminder_slot SET local_time = '22:00', enabled = 1 WHERE name = 'dinner';
UPDATE reminder_slot SET local_time = '00:00', enabled = 1 WHERE name = 'summary';
