-- Final mark maximum per subject: adds subject.subFinalMax, widens
-- enrollment.enrFinalMark and replaces its 0-20 check with triggers.
-- Run once, after a backup:
--   mysql.exe -u root -h 127.0.0.1 emse < database\migrations\2026-12-24-final-mark-max.sql
-- Existing subjects get 20, so every mark already entered keeps its meaning.
USE emse;

ALTER TABLE subject
  ADD COLUMN subFinalMax DECIMAL(5,2) NOT NULL DEFAULT 100.00
    COMMENT 'Final mark maximum (above 0, up to 999.99); final marks are stored out of it. Locked once a final mark exists'
    AFTER subAssessType,
  ADD CONSTRAINT ck_subject_final_max CHECK (subFinalMax > 0);
UPDATE subject SET subFinalMax = 20.00;

ALTER TABLE enrollment DROP CHECK ck_enr_final;
ALTER TABLE enrollment
  MODIFY COLUMN enrFinalMark DECIMAL(5,2) NULL
    COMMENT 'Actual final mark as typed, 0 to subject.subFinalMax (trigger); NOT NULL means the record is complete',
  ADD CONSTRAINT ck_enr_final CHECK (enrFinalMark >= 0);

DELIMITER $$

-- Final mark: at most the subject's maximum (subFinalMax).
CREATE TRIGGER trg_enrollment_final_max_bi
BEFORE INSERT ON enrollment
FOR EACH ROW
BEGIN
  IF NEW.enrFinalMark IS NOT NULL AND NEW.enrFinalMark > (
       SELECT s.subFinalMax FROM subject_offering so JOIN subject s ON s.subID = so.subID
        WHERE so.offerID = NEW.offerID) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'final mark is above the subject''s final mark maximum';
  END IF;
END$$

CREATE TRIGGER trg_enrollment_final_max_bu
BEFORE UPDATE ON enrollment
FOR EACH ROW
BEGIN
  IF NEW.enrFinalMark IS NOT NULL AND NEW.enrFinalMark > (
       SELECT s.subFinalMax FROM subject_offering so JOIN subject s ON s.subID = so.subID
        WHERE so.offerID = NEW.offerID) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'final mark is above the subject''s final mark maximum';
  END IF;
END$$

-- The final mark maximum cannot change once any final mark exists for the
-- subject (a new maximum would reinterpret the marks already entered).
-- Dataset uploads do not lock it: training data is stored on 0-20.
CREATE TRIGGER trg_subject_final_max_lock
BEFORE UPDATE ON subject
FOR EACH ROW
BEGIN
  IF NEW.subFinalMax <> OLD.subFinalMax AND EXISTS (
       SELECT 1 FROM enrollment e JOIN subject_offering so ON so.offerID = e.offerID
        WHERE so.subID = OLD.subID AND e.enrFinalMark IS NOT NULL) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'final mark maximum is locked: final marks have been entered';
  END IF;
END$$

DELIMITER ;
