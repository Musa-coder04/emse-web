-- Renames engagement to activities; retrain every subject afterwards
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
