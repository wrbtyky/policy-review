from scripts.scan_tracked_secrets import scan_text


def finding_names(relative: str, text: str) -> set[str]:
    return {name for _, name in scan_text(relative, text)}


def test_personal_infrastructure_is_rejected_even_in_environment_examples() -> None:
    public_ip = ".".join(("43", "162", "107", "129"))
    personal_domain = ".".join(("review", "selfeve", "com"))
    operator_home = "/home/" + "ubuntu" + "/customers"

    findings = finding_names(
        ".env.production.example",
        f"APP_DOMAIN={personal_domain}\nSERVER_IP={public_ip}\nCUSTOMERS={operator_home}\n",
    )

    assert findings == {"operator-home-path", "personal-domain", "public-server-ip"}


def test_documentation_placeholders_and_private_networks_are_allowed() -> None:
    text = "\n".join(
        (
            "APP_DOMAIN=review.example.com",
            "SERVER_IP=YOUR_SERVER_IP",
            "CUSTOMERS=/home/YOUR_SSH_USER/customers",
            "BRIDGE=172.17.0.1:8788",
            "LOOPBACK=127.0.0.1:8642",
        )
    )

    assert finding_names("docs/DEPLOYMENT_ZH.md", text) == set()
