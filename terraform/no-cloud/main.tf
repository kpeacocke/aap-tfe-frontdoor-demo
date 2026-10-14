terraform {
  required_version = ">= 1.6, < 2.0"
}

variable "name" {
  type = string
}
variable "environment" {
  type = string
  validation {
    condition     = contains(["test", "dc1", "dc2"], var.environment)
    error_message = "Use test, dc1 or dc2."
  }
}
variable "vlan_id" {
  type = number
  validation {
    condition     = var.vlan_id >= 1 && var.vlan_id <= 4094 && floor(var.vlan_id) == var.vlan_id
    error_message = "VLAN must be an integer from 1 to 4094."
  }
}
variable "subnet_cidr" {
  type = string
  validation {
    condition     = can(cidrnetmask(var.subnet_cidr)) && can(cidrhost(var.subnet_cidr, 10))
    error_message = "Use an IPv4 subnet with space for host 10."
  }
}
variable "change_reference" {
  type = string
}

# Deliberately no infrastructure provider or cloud account in v0.1.
resource "terraform_data" "network_service" {
  input = {
    network_name     = var.name
    environment      = var.environment
    vlan_id          = var.vlan_id
    subnet_cidr      = var.subnet_cidr
    gateway          = cidrhost(var.subnet_cidr, 1)
    service_ip       = cidrhost(var.subnet_cidr, 10)
    change_reference = var.change_reference
    simulated        = true
  }
}
output "network_service" {
  value = terraform_data.network_service.output
}
