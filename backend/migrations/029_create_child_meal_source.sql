-- 아이별 급식 출처. 형제가 서로 다른 초등학교·유치원·어린이집에 다닐 수 있다.
-- 021의 가구 출처는 현재 프로필의 아이마다 같은 값으로 옮긴다. 이후 API는 household_meal_source를 읽지 않는다.
-- member_id가 없는 구형 프로필 항목은 옮기지 않는다(NOT NULL 실패로 테이블만 남고 재실행이 막히지 않게).
-- (household_meal_source 삭제는 새 API 배포를 확인한 뒤 별도 마이그레이션으로 한다.)
CREATE TABLE child_meal_source (
    household_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    child_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    kind VARCHAR(20) NOT NULL,
    institution_name VARCHAR(100) NOT NULL,
    source_id VARCHAR(191) NOT NULL,
    version BIGINT NOT NULL,
    updated_at DATETIME(6) NOT NULL,
    PRIMARY KEY (household_id, child_id),
    CONSTRAINT fk_child_meal_source_household
        FOREIGN KEY (household_id) REFERENCES household (id),
    CONSTRAINT ck_child_meal_source_kind
        CHECK (kind IN ('elementary_school', 'kindergarten', 'daycare')),
    CONSTRAINT ck_child_meal_source_version CHECK (version > 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

INSERT INTO child_meal_source
    (household_id, child_id, kind, institution_name, source_id, version, updated_at)
SELECT source.household_id, member.member_id, source.kind, source.institution_name,
       source.source_id, 1, source.updated_at
FROM household_meal_source AS source
JOIN household_profile AS profile ON profile.household_id = source.household_id
CROSS JOIN JSON_TABLE(
    profile.profile, '$.members[*]'
    COLUMNS (
        member_id CHAR(36) PATH '$.member_id',
        kind VARCHAR(10) PATH '$.kind'
    )
) AS member
WHERE member.kind = 'child'
  AND member.member_id IS NOT NULL;
