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
variable "availability_zone" { type = string }
variable "account_id" { type = string }
variable "ami_id" { type = string }
variable "subnet_id" { type = string }
variable "security_group_id" { type = string }
variable "instance_type" { type = string }
variable "create_network" {
  type    = bool
  default = false
}
provider "aws" {
  region              = var.region
  allowed_account_ids = [var.account_id]
}
# The default launcher path owns an isolated network in this same workspace.
# Existing explicitly selected network resources are never owned or destroyed.
locals {
  demo_tags = {
    RequestId = var.request_id
    Owner     = var.owner
    ManagedBy = "aap-ec2-demo"
  }
}
resource "aws_vpc" "demo" {
  count      = var.create_network ? 1 : 0
  cidr_block = "10.78.0.0/24"
  tags       = merge(local.demo_tags, { Name = "${var.hostname}-vpc" })
}
resource "aws_subnet" "demo" {
  count                   = var.create_network ? 1 : 0
  vpc_id                  = aws_vpc.demo[0].id
  availability_zone       = var.availability_zone
  cidr_block              = "10.78.0.0/26"
  map_public_ip_on_launch = false
  tags                    = merge(local.demo_tags, { Name = "${var.hostname}-subnet" })
}
resource "aws_security_group" "demo" {
  count       = var.create_network ? 1 : 0
  name_prefix = "ec2-demo-"
  description = "Isolated EC2 workflow demo; enterprise integrations are mocked"
  vpc_id      = aws_vpc.demo[0].id
  ingress     = []
  egress      = []
  tags        = local.demo_tags
}
resource "aws_instance" "ec2" {
  ami                         = var.ami_id
  instance_type               = var.instance_type
  subnet_id                   = var.create_network ? aws_subnet.demo[0].id : var.subnet_id
  vpc_security_group_ids      = [var.create_network ? aws_security_group.demo[0].id : var.security_group_id]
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
