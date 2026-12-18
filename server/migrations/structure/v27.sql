-- v27: skill params, the non-secret counterpart of service_tokens.
--
-- Free-form configuration for a skill's tools and scripts, set with
-- `slbp skill-param`. Values are plain strings; the consumer decides whether one
-- is JSON, space-delimited, etc. skill_name is not checked against known skills,
-- because custom skills live in project folders rather than the database.
--
-- The _bin collation makes names case-sensitive, like skill ids.
CREATE TABLE skill_params (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  skill_name VARCHAR(255) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
  name VARCHAR(255) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
  value MEDIUMTEXT NOT NULL,
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,

  PRIMARY KEY (id),
  UNIQUE KEY uq_skill_params_skill_name (skill_name, name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
