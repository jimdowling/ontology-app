# SPDX-FileCopyrightText: Copyright (c) 2026, Hopsworks AB
# SPDX-License-Identifier: Apache-2.0

"""The system's chat agent: a Hopsworks agent deployment in front of the app's chat.

The agent (:mod:`auto_ontology.agent.app`) speaks AG-UI through the
Hopsworks agent SDK, which gives the conversation its memory, its traces and
the feedback recorded on them. A question is answered by the app's chat
(:mod:`auto_ontology.server.chat`), which reads the ontology: the agent asks
it for the member who is chatting (:mod:`auto_ontology.agent.engine`), over
the link both sides keep in the system directory
(:mod:`auto_ontology.agent.link`), and turns what it streams into the turn
(:mod:`auto_ontology.agent.turn`).
"""
