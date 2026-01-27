"""CloudKit-related helpers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .nskeyed import unpack_nskeyed_archive


@dataclass
class AppleCloudKitShareParticipant:
    email: str | None = None
    record_id: str | None = None
    first_name: str | None = None
    last_name: str | None = None
    middle_name: str | None = None
    name_prefix: str | None = None
    name_suffix: str | None = None
    name_phonetic: str | None = None
    phone: str | None = None
    nickname: str | None = None

    @classmethod
    def to_csv_headers(cls) -> list[str]:
        return [
            "email",
            "record_id",
            "first_name",
            "last_name",
            "middle_name",
            "name_prefix",
            "name_suffix",
            "name_phonetic",
            "phone",
        ]

    def to_csv(self) -> list[str | None]:
        return [
            self.email,
            self.record_id,
            self.first_name,
            self.last_name,
            self.middle_name,
            self.name_prefix,
            self.name_suffix,
            self.name_phonetic,
            self.phone,
        ]

    def prepare_json(self) -> dict[str, Any]:
        return {
            "email": self.email,
            "record_id": self.record_id,
            "first_name": self.first_name,
            "last_name": self.last_name,
            "middle_name": self.middle_name,
            "name_prefix": self.name_prefix,
            "name_suffix": self.name_suffix,
            "name_phonetic": self.name_phonetic,
            "phone": self.phone,
        }


class AppleCloudKitRecord:
    def __init__(self) -> None:
        self.share_participants: list[AppleCloudKitShareParticipant] = []
        self.server_record_data: bytes | None = None
        self.cloudkit_last_modified_device: str | None = None
        self.cloudkit_creator_record_id: str | None = None
        self.cloudkit_modifier_record_id: str | None = None
        self.parent_uuid: str | None = None

    def add_cloudkit_sharing_data(self, cloudkit_data: bytes) -> int:
        unpacked = unpack_nskeyed_archive(cloudkit_data)
        total = 0
        participants = None
        if isinstance(unpacked, dict):
            participants = unpacked.get("Participants")
        if participants and isinstance(participants, dict):
            objects = participants.get("NS.objects")
            if isinstance(objects, list):
                for participant in objects:
                    user_identity = (
                        participant.get("UserIdentity") if isinstance(participant, dict) else None
                    )
                    if not user_identity:
                        continue
                    tmp = AppleCloudKitShareParticipant()
                    lookup_info = user_identity.get("LookupInfo")
                    if lookup_info:
                        tmp.email = lookup_info.get("EmailAddress")
                        tmp.phone = lookup_info.get("PhoneNumber")
                    record = user_identity.get("UserRecordID")
                    if record:
                        tmp.record_id = record.get("RecordName")
                    name_components = user_identity.get("NameComponents")
                    if name_components and "NS.nameComponentsPrivate" in name_components:
                        nc = name_components["NS.nameComponentsPrivate"]
                        tmp.name_prefix = nc.get("NS.namePrefix")
                        tmp.first_name = nc.get("NS.givenName")
                        tmp.middle_name = nc.get("NS.middleName")
                        tmp.last_name = nc.get("NS.familyName")
                        tmp.name_suffix = nc.get("NS.nameSuffix")
                        tmp.nickname = nc.get("NS.nickname")
                        tmp.name_phonetic = nc.get("NS.phoneticRepresentation")
                    self.share_participants.append(tmp)
                    total += 1
        return total

    def add_cloudkit_server_record_data(self, server_record_data: bytes) -> None:
        self.server_record_data = server_record_data
        unpacked = unpack_nskeyed_archive(server_record_data)
        if isinstance(unpacked, dict):
            root = unpacked
            if "ModifiedByDevice" in root:
                self.cloudkit_last_modified_device = root.get("ModifiedByDevice")
            if "CreatorUserRecordID" in root and isinstance(root.get("CreatorUserRecordID"), dict):
                self.cloudkit_creator_record_id = root.get("CreatorUserRecordID", {}).get(
                    "RecordName"
                )
            if "LastModifiedUserRecordID" in root and isinstance(
                root.get("LastModifiedUserRecordID"), dict
            ):
                self.cloudkit_modifier_record_id = root.get("LastModifiedUserRecordID", {}).get(
                    "RecordName"
                )
            if root.get("RecordType") == "Folder" and root.get("ParentReference"):
                parent_ref = root.get("ParentReference")
                if isinstance(parent_ref, dict):
                    record_id = parent_ref.get("recordID")
                    if isinstance(record_id, dict):
                        self.parent_uuid = record_id.get("RecordName")

    def cloud_kit_record_known(self, record_id: str | None) -> AppleCloudKitShareParticipant | None:
        if not record_id:
            return None
        for participant in self.share_participants:
            if participant.record_id == record_id:
                return participant
        return None
