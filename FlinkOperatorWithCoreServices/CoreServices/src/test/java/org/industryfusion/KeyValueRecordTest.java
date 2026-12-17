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

import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.*;
import org.industryfusion.*;
import org.industryfusion.AlertKeyObject;
import java.lang.String;
import static org.mockito.Mockito.mock;


class KeyValueRecordTest {

    @Test
    void testGetKeyReturnsSetKey() {
        AlertKeyObject mockKey = mock(AlertKeyObject.class);
        AlertValueObject mockValue = mock(AlertValueObject.class);
        KeyValueRecord record = new KeyValueRecord(mockKey, mockValue, "testKey");

        assertSame(mockKey, record.getKey());
    }

    @Test
    void testGetKeyWhenKeyIsNull() {
        KeyValueRecord record = new KeyValueRecord(null, null, null);

        assertNull(record.getKey());
    }

    @Test
    void testSetKeyAndGetKey() {
        KeyValueRecord record = new KeyValueRecord();
        AlertKeyObject mockKey = mock(AlertKeyObject.class);

        record.setKey(mockKey);

        assertSame(mockKey, record.getKey());
    }
}