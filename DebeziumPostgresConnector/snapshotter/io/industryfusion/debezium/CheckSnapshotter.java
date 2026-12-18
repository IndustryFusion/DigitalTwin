/*
 * Copyright (c) 2026 IndustryFusion Foundation
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *    http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */
package io.industryfusion.debezium;

import io.debezium.spi.snapshot.Snapshotter;
import java.util.ServiceLoader;

/**
 * Run in the image build: Debezium finds the snapshot mode by its name, as the
 * connector does for snapshot.mode.custom.name, and it streams from the slot
 * after the snapshot of every start.
 */
public final class CheckSnapshotter {
    private CheckSnapshotter() {
    }

    public static void main(String[] args) {
        for (Snapshotter s : ServiceLoader.load(Snapshotter.class)) {
            if (AlwaysFromSlotSnapshotter.NAME.equals(s.name())) {
                if (s.shouldStreamEventsStartingFromSnapshot() || !s.shouldSnapshotData(true, false) || !s.shouldStream()) {
                    throw new IllegalStateException(s.name() + " does not snapshot at every start and stream from the slot");
                }
                System.out.println("snapshot mode " + s.name() + " found");
                return;
            }
        }
        throw new IllegalStateException("no snapshot mode " + AlwaysFromSlotSnapshotter.NAME);
    }
}
