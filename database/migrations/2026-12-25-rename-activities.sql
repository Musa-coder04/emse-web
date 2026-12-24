-- Renames engagement to activities (extra-curricular activities, yes/no),
-- in dataset_record and enrollment. Values are unchanged.
-- Run once, after a backup:
--   mysql.exe -u root -h 127.0.0.1 emse < database\migrations\2026-12-25-rename-activities.sql
-- Saved models list "engagement" as a feature and will no longer load:
-- retrain every subject afterwards.
USE emse;

ALTER TABLE dataset_record DROP CHECK ck_rec_engagement;
ALTER TABLE dataset_record
  CHANGE COLUMN recEngagement recActivities TINYINT UNSIGNED NULL COMMENT '1 = yes, 0 = no',
  ADD CONSTRAINT ck_rec_activities CHECK (recActivities IN (0, 1));

ALTER TABLE enrollment DROP CHECK ck_enr_engagement;
ALTER TABLE enrollment
  CHANGE COLUMN enrEngagement enrActivities TINYINT UNSIGNED NULL
    COMMENT '1 = takes part in extra-curricular activities, 0 = does not',
  ADD CONSTRAINT ck_enr_activities CHECK (enrActivities IN (0, 1));
