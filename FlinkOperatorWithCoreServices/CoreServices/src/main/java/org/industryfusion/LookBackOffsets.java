/*
 * Copyright (c) 2026 IndustryFusion Foundation
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *   http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */

package org.industryfusion;

import java.util.Collection;
import java.util.Map;

import org.apache.flink.connector.kafka.source.enumerator.initializer.OffsetsInitializer;
import org.apache.kafka.clients.consumer.OffsetResetStrategy;
import org.apache.kafka.common.TopicPartition;

/**
 * Starts reading a look-back time before the start of the reader, so that a
 * restart loses neither an alert that waited nor one written meanwhile (openspec
 * contracts/alert-forwarding). The job has no checkpoints: the time is taken
 * whenever the source starts, after a failure inside Flink as after a new
 * submission, and not once when the job is built.
 */
public class LookBackOffsets implements OffsetsInitializer {
    private static final long serialVersionUID = 1L;

    private final long lookBack;

    /** @param lookBack in milliseconds */
    public LookBackOffsets(final long lookBack) {
        this.lookBack = lookBack;
    }

    @Override
    public Map<TopicPartition, Long> getPartitionOffsets(final Collection<TopicPartition> partitions,
            final PartitionOffsetsRetriever retriever) {
        return OffsetsInitializer.timestamp(System.currentTimeMillis() - lookBack).getPartitionOffsets(partitions, retriever);
    }

    @Override
    public OffsetResetStrategy getAutoOffsetResetStrategy() {
        return OffsetResetStrategy.LATEST;
    }
}
