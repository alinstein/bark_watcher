-- Enable pgvector extension
CREATE EXTENSION IF NOT EXISTS vector;

-- Events table for storing detected events
CREATE TABLE IF NOT EXISTS events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    timestamp TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    event_type VARCHAR(50) NOT NULL,
    description TEXT,
    confidence FLOAT,
    duration_seconds FLOAT,
    thumbnail_path VARCHAR(255),
    video_path VARCHAR(255),
    metadata JSONB DEFAULT '{}',
    embedding vector(384),  -- For sentence-transformers/all-MiniLM-L6-v2
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Index for vector similarity search (HNSW works on empty tables, unlike IVFFlat)
CREATE INDEX IF NOT EXISTS events_embedding_idx ON events
USING hnsw (embedding vector_cosine_ops);

-- Index for timestamp queries
CREATE INDEX IF NOT EXISTS events_timestamp_idx ON events (timestamp DESC);

-- Index for event type queries
CREATE INDEX IF NOT EXISTS events_type_idx ON events (event_type);

-- Daily summaries table
CREATE TABLE IF NOT EXISTS daily_summaries (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    date DATE NOT NULL UNIQUE,
    summary TEXT NOT NULL,
    activity_score FLOAT,
    highlight_clips JSONB DEFAULT '[]',
    metadata JSONB DEFAULT '{}',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Alerts table
CREATE TABLE IF NOT EXISTS alerts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    timestamp TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    alert_type VARCHAR(50) NOT NULL,
    priority VARCHAR(20) NOT NULL,
    message TEXT NOT NULL,
    acknowledged BOOLEAN DEFAULT FALSE,
    event_id UUID REFERENCES events(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Index for unacknowledged alerts
CREATE INDEX IF NOT EXISTS alerts_unack_idx ON alerts (acknowledged) WHERE NOT acknowledged;
