mock_provider "aws" {}
variables {
  request_id        = "REQ-TEST"
  hostname          = "demo-web"
  owner             = "demo-user"
  region            = "us-east-1"
  availability_zone = "us-east-1a"
  account_id        = "123456789012"
  ami_id            = "ami-0123456789abcdef0"
  instance_type     = "t3.micro"
  subnet_id         = ""
  security_group_id = ""
}
run "managed_network" {
  command = plan
  variables {
    create_network = true
  }
  assert {
    condition     = aws_subnet.demo[0].availability_zone == var.availability_zone && length(aws_vpc.demo) == 1 && length(aws_subnet.demo) == 1 && length(aws_security_group.demo) == 1
    error_message = "The demo must plan its own network without a default VPC."
  }
  assert {
    condition     = !aws_instance.ec2.associate_public_ip_address && length(aws_security_group.demo[0].ingress) == 0 && length(aws_security_group.demo[0].egress) == 0
    error_message = "The managed demo must remain isolated."
  }
}
run "existing_network" {
  command = plan
  variables {
    create_network    = false
    subnet_id         = "subnet-0123456789abcdef0"
    security_group_id = "sg-0123456789abcdef0"
  }
  assert {
    condition     = length(aws_vpc.demo) == 0 && length(aws_subnet.demo) == 0 && length(aws_security_group.demo) == 0 && aws_instance.ec2.subnet_id == var.subnet_id
    error_message = "Explicit networking must be reused, not managed or deleted."
  }
}
