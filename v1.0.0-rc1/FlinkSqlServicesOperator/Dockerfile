FROM python:3.12 as precheck
RUN pip3 install kubernetes==35.0.0 kopf==1.37.3 oisp pycodestyle==2.15.0 pylint==4.2.0 astroid==4.4.1 coverage aiounittest pytimeparse
ADD test/requirements.txt /opt/test/
RUN cd /opt/test && pip3 install -r requirements.txt
ADD *.py /opt/
ADD test/*.py /opt/test/
RUN PYTHONPATH=/opt python3 -m pylint --disable=fixme,R0917,C0103 /opt/*.py
RUN PYTHONPATH=/opt coverage run /opt/test/test_beamservicesoperator.py  && \
PYTHONPATH=/opt coverage run -a  /opt/test/test_tables_and_views.py && \
PYTHONPATH=/opt coverage run -a  /opt/test/test_util.py && \
PYTHONPATH=/opt coverage run -a  /opt/test/test_beamsqlstatementsetoperator.py && \
PYTHONPATH=/opt coverage run -a  /opt/test/test_flink_util.py && \
PYTHONPATH=/opt coverage run -a  /opt/test/test_util.py
RUN coverage report --omit "*/test*" -m --fail-under 80

# slim: without compilers and libraries the operator doesn't use, so fewer
# packages under the GPL to distribute with their source (#1527)
FROM python:3.12-slim
RUN pip3 install --no-cache-dir kubernetes==35.0.0 python-json-logger==2.0.7 kopf==1.37.3 oisp pytimeparse
COPY --from=precheck /opt/*.py /opt/
WORKDIR /opt
RUN groupadd -r bsoperator && useradd -r -g bsoperator bsoperator

USER bsoperator

CMD kopf run -A --standalone /opt/beamsqlstatementsetoperator.py /opt/flinkpythonudfoperator.py