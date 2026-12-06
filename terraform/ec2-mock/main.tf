terraform {
  required_version = ">= 1.6, < 2.0"
}
variable "request_id" { type = string }
variable "hostname" { type = string }
variable "owner" { type = string }
# This exercises real Terraform state only. No AWS provider or credentials.
resource "terraform_data" "ec2" {
  input = {
    request_id  = var.request_id
    hostname    = var.hostname
    owner       = var.owner
    instance_id = "MOCK-EC2-${var.request_id}"
    private_ip  = "192.0.2.10"
    simulated   = true
  }
}
output "ec2_service" { value = terraform_data.ec2.output }
