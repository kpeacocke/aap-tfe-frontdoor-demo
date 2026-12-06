terraform {
  required_version = ">= 1.6, < 2.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
}
variable "request_id" { type = string }
variable "hostname" { type = string }
variable "owner" { type = string }
variable "region" { type = string }
variable "account_id" { type = string }
variable "ami_id" { type = string }
variable "subnet_id" { type = string }
variable "security_group_id" { type = string }
variable "instance_type" { type = string }
provider "aws" {
  region              = var.region
  allowed_account_ids = [var.account_id]
}
# One real instance; existing subnet/SG are never owned or destroyed by this demo.
resource "aws_instance" "ec2" {
  ami                         = var.ami_id
  instance_type               = var.instance_type
  subnet_id                   = var.subnet_id
  vpc_security_group_ids      = [var.security_group_id]
  associate_public_ip_address = false
  metadata_options {
    http_tokens = "required"
  }
  root_block_device {
    encrypted             = true
    delete_on_termination = true
  }
  tags = {
    Name      = var.hostname
    RequestId = var.request_id
    Owner     = var.owner
    ManagedBy = "aap-ec2-demo"
  }
}
output "ec2_service" {
  value = {
    request_id  = var.request_id
    hostname    = var.hostname
    owner       = var.owner
    instance_id = aws_instance.ec2.id
    private_ip  = aws_instance.ec2.private_ip
    account_id  = var.account_id
    region      = var.region
    simulated   = false
  }
}
