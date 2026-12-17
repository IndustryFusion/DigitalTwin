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

import org.apache.flink.connector.kafka.sink.KafkaRecordSerializationSchema;
import org.apache.kafka.clients.producer.ProducerRecord;

public class KeyValueRecordSerializer implements KafkaRecordSerializationSchema<KeyValueRecord> {
    private final String topic;

    public KeyValueRecordSerializer(final String topic) {
        this.topic = topic;
    }

    @Override
    public ProducerRecord<byte[], byte[]> serialize(final KeyValueRecord element,
                                                    final KafkaRecordSerializationSchema.KafkaSinkContext context,
                                                    final Long timestamp) {
        final byte[] keyBytes = element.getKey().serialize();
        byte[] valueBytes = null;
        if (element.getValue() != null) {
            valueBytes = element.getValue().serialize();
        }
        return new ProducerRecord<>(topic, keyBytes, valueBytes);
    }
}
