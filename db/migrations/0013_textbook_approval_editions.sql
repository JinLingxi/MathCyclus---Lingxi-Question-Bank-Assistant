CREATE TABLE IF NOT EXISTS textbook_approval_edition (
    base_title TEXT NOT NULL,
    approval_year INTEGER NOT NULL CHECK (approval_year BETWEEN 1900 AND 2199),
    source_url TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (base_title, approval_year)
);

INSERT OR IGNORE INTO textbook_approval_edition (base_title, approval_year, source_url)
VALUES
    ('人教A版高中数学', 2019, 'https://jyt.fujian.gov.cn/xxgk/zywj/201906/P020190624387398295209.pdf'),
    ('人教B版高中数学', 2019, 'https://jyt.fujian.gov.cn/xxgk/zywj/201906/P020190624387398295209.pdf'),
    ('北师大版高中数学', 2019, 'https://jyt.fujian.gov.cn/xxgk/zywj/201906/P020190624387398295209.pdf'),
    ('湘教版高中数学', 2019, 'https://jyt.fujian.gov.cn/xxgk/zywj/201906/P020190624387398295209.pdf'),
    ('苏教版高中数学', 2019, 'https://jyt.fujian.gov.cn/xxgk/zywj/201906/P020190624387398295209.pdf'),
    ('鄂教版高中数学', 2019, 'https://jyt.fujian.gov.cn/xxgk/zywj/201906/P020190624387398295209.pdf'),
    ('沪教版高中数学', 2020, 'https://hudong.moe.gov.cn/srcsite/A26/moe_714/202007/t20200713_472305.html');

UPDATE book
SET title = title || '（' || (
    SELECT approval_year FROM textbook_approval_edition WHERE base_title = book.title
) || '年版）',
    updated_at = CURRENT_TIMESTAMP
WHERE source_code = 'JC' AND (
    SELECT count(*) FROM textbook_approval_edition WHERE base_title = book.title
) = 1;
