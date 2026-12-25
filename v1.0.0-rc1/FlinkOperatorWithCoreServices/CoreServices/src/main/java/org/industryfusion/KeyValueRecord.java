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

public class KeyValueRecord {
    public AlertKeyObject key;
    public AlertValueObject value;
    public String stringKey;

    public KeyValueRecord() {}

    public KeyValueRecord(final AlertKeyObject key, final AlertValueObject value, final String stringKey) {
        this.key = key;
        this.value = value;
        this.stringKey = stringKey;
    }

    public AlertKeyObject getKey() {
        return key;
    }
    public AlertValueObject getValue() {
        return value;
    }
    public void setKey(final AlertKeyObject key) {
        this.key = key;
    }
    public void setValue(final AlertValueObject value) {
        this.value = value;
    }
    public String getStringKey() {
        return stringKey;
    }
    @Override
    public String toString() {
        return "KeyValueRecord{key='" + key + "', value='" + value + "'}";
    }
}
