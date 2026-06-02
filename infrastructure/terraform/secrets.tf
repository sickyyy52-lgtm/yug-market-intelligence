# ── AWS Secrets Manager — all app secrets ─────────────────────────────────────
# Values are set manually after first apply (or via CI/CD secrets rotation).
# ECS task definition references these by ARN.

resource "aws_secretsmanager_secret" "jwt_private_key" {
  name                    = "${local.name}/jwt-private-key"
  description             = "RS256 private key PEM for JWT signing"
  recovery_window_in_days = 7
}

resource "aws_secretsmanager_secret" "vapid_private_key" {
  name                    = "${local.name}/vapid-private-key"
  description             = "VAPID P-256 private key for Web Push"
  recovery_window_in_days = 7
}

resource "aws_secretsmanager_secret" "db_password" {
  name                    = "${local.name}/db-password"
  description             = "TimescaleDB master password"
  recovery_window_in_days = 7
}

resource "aws_secretsmanager_secret" "google_oauth" {
  name                    = "${local.name}/google-oauth"
  description             = "Google OAuth client_id and client_secret (JSON)"
  recovery_window_in_days = 7
}

resource "aws_secretsmanager_secret" "dhan_api_key" {
  name                    = "${local.name}/dhan-api-key"
  description             = "Dhan HQ WebSocket API credentials (JSON)"
  recovery_window_in_days = 7
}

resource "aws_secretsmanager_secret" "sendgrid_api_key" {
  name                    = "${local.name}/sendgrid-api-key"
  description             = "SendGrid API key for OTP emails"
  recovery_window_in_days = 7
}
