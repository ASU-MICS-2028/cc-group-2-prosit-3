"""Keeping Cognito in step with the users table when an admin changes an account."""

import logging
from typing import Protocol

log = logging.getLogger("sca.identity")


class IdentityProvider(Protocol):
    def invite(self, email: str, name: str, role: str, zone_id: str | None) -> None: ...
    def set_enabled(self, email: str, enabled: bool) -> None: ...


class NoIdentityProvider:
    """Local development: nothing to sync. Users log in with 'Bearer dev:U-xx'."""

    def invite(self, email: str, name: str, role: str, zone_id: str | None) -> None:
        log.info("dev: would invite %s as %s", email, role)

    def set_enabled(self, email: str, enabled: bool) -> None:
        log.info("dev: would %s %s", "enable" if enabled else "disable", email)


class CognitoIdentityProvider:  # pragma: no cover - needs AWS
    """Creates users (Cognito emails a temporary password), sets their group and zone, disables them."""

    def __init__(self, user_pool_id: str, region: str):
        self.pool = user_pool_id
        self.region = region
        self._idp = None

    @property
    def idp(self):
        if self._idp is None:
            import boto3  # provided by the Lambda runtime

            self._idp = boto3.client("cognito-idp", region_name=self.region)
        return self._idp

    def invite(self, email: str, name: str, role: str, zone_id: str | None) -> None:
        attrs = [
            {"Name": "email", "Value": email},
            {"Name": "email_verified", "Value": "true"},
            {"Name": "name", "Value": name},
        ]
        if zone_id:
            attrs.append({"Name": "custom:zone", "Value": zone_id})
        self.idp.admin_create_user(
            UserPoolId=self.pool, Username=email, UserAttributes=attrs, DesiredDeliveryMediums=["EMAIL"]
        )
        self.idp.admin_add_user_to_group(UserPoolId=self.pool, Username=email, GroupName=role)

    def set_enabled(self, email: str, enabled: bool) -> None:
        if enabled:
            self.idp.admin_enable_user(UserPoolId=self.pool, Username=email)
        else:
            self.idp.admin_disable_user(UserPoolId=self.pool, Username=email)
            # End sessions now; the API also refuses suspended users on every request.
            self.idp.admin_user_global_sign_out(UserPoolId=self.pool, Username=email)
