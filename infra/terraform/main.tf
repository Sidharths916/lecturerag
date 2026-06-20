# Layer 5 — Hosting & Deployment
# Layer 6 — Cloud & Compute
#
# Terraform definition for LectureRAG production infrastructure.
# Targets: Render (primary app), Cloudflare R2 (storage), Cloudflare (CDN/DNS).
#
# Usage:
#   cd infra/terraform
#   terraform init
#   terraform plan -var-file=prod.tfvars
#   terraform apply -var-file=prod.tfvars

terraform {
  required_version = ">= 1.6"
  required_providers {
    render = {
      source  = "render-oss/render"
      version = "~> 1.3"
    }
    cloudflare = {
      source  = "cloudflare/cloudflare"
      version = "~> 4.0"
    }
  }

  # Remote state — prevents drift between team members
  backend "s3" {
    bucket = "lecturerag-tf-state"
    key    = "prod/terraform.tfstate"
    region = "us-east-1"
    # encrypt = true  # enable for production
  }
}

# ── Variables ─────────────────────────────────────────────────────────────────

variable "llm_provider"        { default = "gemini" }   # "gemini" or "anthropic"
variable "gemini_api_key"      { sensitive = true; default = "" }
variable "anthropic_api_key"   { sensitive = true; default = "" }
variable "api_key_hashes"      { sensitive = true; default = "" }
variable "cloudflare_zone_id"  {}
variable "domain"              { default = "lecturerag.yourdomain.com" }
variable "render_api_key"      { sensitive = true }

# ── Render web service ────────────────────────────────────────────────────────

provider "render" { api_key = var.render_api_key }

resource "render_web_service" "app" {
  name   = "lecturerag"
  plan   = "starter"          # upgrade to standard for >512 MB RAM
  region = "oregon"

  runtime_source = {
    docker = {
      dockerfile_path = "Dockerfile"
      context         = "."
    }
  }

  env_vars = {
    LLM_PROVIDER      = { value = var.llm_provider }
    GEMINI_API_KEY    = { value = var.gemini_api_key,      is_secret = true }
    ANTHROPIC_API_KEY = { value = var.anthropic_api_key,   is_secret = true }
    API_KEY_HASHES    = { value = var.api_key_hashes,      is_secret = true }
    AUTH_MODE         = { value = "api_key" }
    STORAGE_BACKEND   = { value = "s3" }
    S3_BUCKET         = { value = cloudflare_r2_bucket.storage.name }
    S3_ENDPOINT_URL   = { value = "https://${var.cloudflare_zone_id}.r2.cloudflarestorage.com" }
    WHISPER_MODEL     = { value = "base" }
    CHUNK_WINDOW_SEC  = { value = "30" }
    CHUNK_OVERLAP_SEC = { value = "5" }
    JOB_TTL_HOURS     = { value = "2" }
  }

  health_check_path = "/api/health"
}

# ── Cloudflare R2 bucket (zero-egress object storage) ────────────────────────

provider "cloudflare" {}

resource "cloudflare_r2_bucket" "storage" {
  account_id = var.cloudflare_zone_id
  name       = "lecturerag-prod"
  location   = "WNAM"
}

# ── Cloudflare DNS + CDN for static assets ────────────────────────────────────

resource "cloudflare_record" "app" {
  zone_id = var.cloudflare_zone_id
  name    = "lecturerag"
  type    = "CNAME"
  value   = render_web_service.app.url
  proxied = true   # Cloudflare CDN in front
  ttl     = 1
}

# ── Outputs ───────────────────────────────────────────────────────────────────

output "app_url"     { value = "https://${var.domain}" }
output "render_url"  { value = render_web_service.app.url }
output "r2_bucket"   { value = cloudflare_r2_bucket.storage.name }
