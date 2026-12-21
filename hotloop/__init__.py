# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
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

__version__ = "0.3.0a39.dev0"

from .decorator import (
    hotloop,
    HotloopError,
    HotloopNativeExecutionError,
    HotloopFallbackWarning,
    inspect_dispatch,
    explain_fallback,
    why,
)

__all__ = [
    "__version__",
    "hotloop",
    "HotloopError",
    "HotloopNativeExecutionError",
    "HotloopFallbackWarning",
    "inspect_dispatch",
    "explain_fallback",
    "why",
]

