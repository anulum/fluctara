# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Retain and expire consent proofs independently of subject choices
"""Retain and expire consent proofs independently of subject choices."""

from __future__ import annotations

from collections.abc import Sequence

from fluctara.privacy import consent_proof
from fluctara.privacy._rights_db import RightsDatabase
from fluctara.privacy.consent_proof import ConsentProof


class ConsentProofs(RightsDatabase):
    """Retain and expire consent proofs independently of subject choices."""

    def retain_consent_proofs(
        self, subject_id: str, job_id: str, proofs: Sequence[ConsentProof]
    ) -> int:
        """Keep the minimised proof of each consent decision before an erasure deletes it.

        Parameters
        ----------
        subject_id : str
            The account being erased; only its keyed hash is stored.
        job_id : str
            The erasure job capturing the proofs.
        proofs : Sequence[ConsentProof]
            The decisions one component held.

        Returns
        -------
        int
            How many proofs were newly kept. A repeated capture of the same decision, as in a
            retried job, keeps nothing twice.

        Raises
        ------
        Exception
            The consent proof retention transaction failed.
        """
        if not proofs:
            return 0
        subject_ref = self.subject_ref(subject_id)
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                stored = consent_proof.insert_proofs(
                    self._conn, subject_ref, job_id, self._current_time(), proofs
                )
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
        return stored

    def consent_proofs(self, subject_id: str) -> list[dict[str, object]]:
        """Return the consent proofs kept for ``subject_id``, oldest decision first.

        Parameters
        ----------
        subject_id : str
            The erased account.

        Returns
        -------
        list[dict[str, object]]
            The stored proof columns.
        """
        with self._lock:
            return consent_proof.proofs_for(self._conn, self.subject_ref(subject_id))

    def purge_expired_consent_proofs(self) -> int:
        """Delete every consent proof whose three-year retention period has ended.

        Returns
        -------
        int
            How many proofs were deleted.

        Raises
        ------
        Exception
            The expired proof deletion transaction failed.
        """
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                deleted = consent_proof.delete_expired(self._conn, self._current_time())
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
        return deleted
