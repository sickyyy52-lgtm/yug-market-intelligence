# ── RDS PostgreSQL 16 (TimescaleDB extension) ─────────────────────────────────
resource "aws_db_subnet_group" "main" {
  name       = "${local.name}-db-subnets"
  subnet_ids = aws_subnet.private[*].id
}

resource "aws_db_parameter_group" "timescale" {
  name   = "${local.name}-pg16-timescale"
  family = "postgres16"

  parameter {
    name  = "shared_preload_libraries"
    value = "timescaledb"
  }
  parameter {
    name  = "max_connections"
    value = "200"
  }
  parameter {
    name  = "log_min_duration_statement"
    value = "1000"   # log queries > 1s
  }
}

resource "aws_db_instance" "main" {
  identifier = "${local.name}-db"

  engine         = "postgres"
  engine_version = "16.3"
  instance_class = var.db_instance_class

  allocated_storage     = var.db_allocated_storage
  max_allocated_storage = 200
  storage_type          = "gp3"
  storage_encrypted     = true

  db_name  = var.db_name
  username = "igrix"
  # Password sourced from Secrets Manager — set via aws_secretsmanager_secret_version
  password = "PLACEHOLDER_ROTATED_BY_SECRETS_MANAGER"

  parameter_group_name = aws_db_parameter_group.timescale.name
  db_subnet_group_name = aws_db_subnet_group.main.name
  vpc_security_group_ids = [aws_security_group.rds.id]

  multi_az               = true
  publicly_accessible    = false
  deletion_protection    = true
  skip_final_snapshot    = false
  final_snapshot_identifier = "${local.name}-db-final-snapshot"

  backup_retention_period = 7
  backup_window           = "01:00-02:00"
  maintenance_window      = "sat:03:00-sat:04:00"

  enabled_cloudwatch_logs_exports = ["postgresql", "upgrade"]

  performance_insights_enabled          = true
  performance_insights_retention_period = 7

  lifecycle {
    ignore_changes = [password]   # managed by Secrets Manager rotation
  }
}
