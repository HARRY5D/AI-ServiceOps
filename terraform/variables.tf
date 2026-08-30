variable "aws_region" {
  description = "AWS region to deploy into"
  type        = string
  default     = "us-east-1"
}

variable "instance_type" {
  description = "EC2 instance type (t3.micro is free-tier eligible)"
  type        = string
  default     = "t3.micro"
}

variable "key_name" {
  description = "Name of the AWS EC2 key pair (must match ~/.ssh/<key_name>.pub)"
  type        = string
}

variable "project_name" {
  description = "Project name used as prefix for all resource names"
  type        = string
  default     = "ai-serviceops"
}

variable "github_username" {
  description = "GitHub username for cloning the repo in user_data"
  type        = string
}

variable "repo_name" {
  description = "GitHub repository name"
  type        = string
  default     = "ai-serviceops"
}
