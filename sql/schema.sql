-- CS2 赛事订阅与提醒系统 - 数据库初始化脚本 (MySQL 8.0)
-- 约定：所有时间字段统一存储 UTC 时间，展示时再按用户时区转换

CREATE TABLE IF NOT EXISTS users (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY COMMENT '用户ID',
    username VARCHAR(50) NOT NULL COMMENT '用户名',
    email VARCHAR(100) NOT NULL COMMENT '邮箱（用于登录和接收提醒）',
    password_hash VARCHAR(255) NOT NULL COMMENT '加密后的密码哈希',
    is_active TINYINT(1) NOT NULL DEFAULT 1 COMMENT '是否启用：1启用 0禁用',
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
    UNIQUE KEY uk_users_email (email),
    UNIQUE KEY uk_users_username (username)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='用户表';

CREATE TABLE IF NOT EXISTS teams (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY COMMENT '战队ID',
    name VARCHAR(100) NOT NULL COMMENT '战队全称（如 Natus Vincere）',
    short_name VARCHAR(20) DEFAULT NULL COMMENT '战队简称（如 NaVi、FaZe）',
    logo_url VARCHAR(255) DEFAULT NULL COMMENT '队标链接',
    external_id VARCHAR(64) DEFAULT NULL COMMENT '外部数据源战队ID（抓取赛程时用于去重匹配）',
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
    UNIQUE KEY uk_teams_name (name),
    UNIQUE KEY uk_teams_external_id (external_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='战队表';

CREATE TABLE IF NOT EXISTS subscriptions (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY COMMENT '订阅记录ID',
    user_id BIGINT UNSIGNED NOT NULL COMMENT '用户ID',
    team_id BIGINT UNSIGNED NOT NULL COMMENT '战队ID',
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '订阅时间',
    UNIQUE KEY uk_user_team (user_id, team_id),
    KEY idx_team_id (team_id),
    CONSTRAINT fk_subscriptions_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    CONSTRAINT fk_subscriptions_team FOREIGN KEY (team_id) REFERENCES teams (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='用户战队订阅表';

CREATE TABLE IF NOT EXISTS matches (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY COMMENT '比赛ID',
    external_id VARCHAR(64) DEFAULT NULL COMMENT '外部数据源比赛ID（防重复抓取入库）',
    tournament_name VARCHAR(150) NOT NULL COMMENT '赛事名称（如 IEM Katowice / Major）',
    team_a_id BIGINT UNSIGNED NOT NULL COMMENT 'A队ID',
    team_b_id BIGINT UNSIGNED NOT NULL COMMENT 'B队ID',
    start_time DATETIME NOT NULL COMMENT '预计开赛时间（UTC）',
    status VARCHAR(20) NOT NULL DEFAULT 'upcoming' COMMENT '状态：upcoming未开始 / live进行中 / finished已结束 / cancelled已取消',
    bo_format TINYINT UNSIGNED NOT NULL DEFAULT 3 COMMENT '赛制：1=BO1, 3=BO3, 5=BO5',
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
    UNIQUE KEY uk_matches_external_id (external_id),
    KEY idx_status_start_time (status, start_time),
    KEY idx_team_a_id (team_a_id),
    KEY idx_team_b_id (team_b_id),
    CONSTRAINT fk_matches_team_a FOREIGN KEY (team_a_id) REFERENCES teams (id),
    CONSTRAINT fk_matches_team_b FOREIGN KEY (team_b_id) REFERENCES teams (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='赛程表';

CREATE TABLE IF NOT EXISTS reminder_logs (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY COMMENT '提醒记录ID',
    user_id BIGINT UNSIGNED NOT NULL COMMENT '接收提醒的用户ID',
    match_id BIGINT UNSIGNED NOT NULL COMMENT '对应比赛ID',
    remind_before_minutes SMALLINT UNSIGNED NOT NULL DEFAULT 30 COMMENT '提前多少分钟提醒（如30）',
    status VARCHAR(20) NOT NULL DEFAULT 'pending' COMMENT '发送状态：pending待发送 / sent已发送 / failed发送失败',
    error_message VARCHAR(500) DEFAULT NULL COMMENT '发送失败原因（成功时为NULL）',
    sent_at DATETIME DEFAULT NULL COMMENT '实际发送时间（UTC）',
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
    UNIQUE KEY uk_user_match_window (user_id, match_id, remind_before_minutes),
    KEY idx_match_id (match_id),
    KEY idx_status_created_at (status, created_at),
    CONSTRAINT fk_reminder_logs_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    CONSTRAINT fk_reminder_logs_match FOREIGN KEY (match_id) REFERENCES matches (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='开赛提醒记录表';
