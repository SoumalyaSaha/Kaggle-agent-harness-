# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
# Copyright 2026 LedgerMesh contributors: entry-point shim (see harness.py).

"""LedgerMesh server entry point.

Starts the WebSocket serve-protocol server (via taskbridge) delegating
each task session to `harness.solve` -- the custom-openai agent loop
extended with the LedgerMesh identity/register/unit verification layer.
Started by the `serve` command in submission.yaml on `$PORT`.
"""

import harness
import taskbridge

if __name__ == "__main__":
    taskbridge.run(harness.solve)
